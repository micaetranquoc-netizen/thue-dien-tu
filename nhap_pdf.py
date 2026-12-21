"""Ghép file PDF hóa đơn gốc (người bán gửi qua email / tải về) với hóa đơn đã tải từ cổng thuế,
và lấy PDF/XML đính kèm từ hộp thư email (IMAP).

Ghép theo nội dung PDF: MST đối tác + ký hiệu + số hóa đơn + tổng tiền (đọc chữ trong PDF, có dùng cả tên file).
"""
import email
import imaplib
import os
import re
import shutil
import zipfile
from datetime import datetime, timedelta
from email.header import decode_header


def chu_pdf(f):
    try:
        import logging
        logging.getLogger("pypdf").setLevel(logging.ERROR)
        import pypdf
        r = pypdf.PdfReader(f)
        return "\n".join((p.extract_text() or "") for p in r.pages[:3])
    except Exception:
        return ""


def _tien(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return []
    if not v:
        return []
    s = f"{abs(v):,.0f}"
    return [s.replace(",", "."), s, s.replace(",", " ")]


def ghep(f, rows):
    """rows: list hóa đơn (có mst_ban/mst_mua/ky_hieu/so/tong/chua_thue). Trả (row, điểm) hoặc (None, lý do)."""
    t = chu_pdf(f)
    if not t.strip():
        return None, "PDF không đọc được chữ (ảnh scan?)"
    phang = re.sub(r"\s+", " ", t)
    so_lien = re.sub(r"[\s.\-]", "", t)  # MST có thể in rời từng số "0 3 1 8 7 3 8 2 8 6"
    ten = os.path.basename(f)
    ung = []
    for r in rows:
        kh = (r.get("ky_hieu") or "")[-6:]
        if not kh or (kh not in phang and kh not in ten):
            continue
        dt = [m for m in (r.get("mst_ban"), r.get("mst_mua")) if m]
        if not any(m.replace("-", "") in so_lien or m in ten for m in dt):
            continue
        so = str(r.get("so") or "").lstrip("0")
        if not so:
            continue
        d = 0
        if re.search(rf"(?:Số|No\.?)[^0-9]{{0,40}}0*{so}\b", phang, re.I):
            d += 4
        elif re.search(rf"(?<![\d.,]){'0*' + so}(?![\d.,])", phang) or re.search(rf"(?<!\d)0*{so}(?!\d)", ten):
            d += 2
        if any(x in phang for x in _tien(r.get("tong"))):
            d += 3
        if any(x in phang for x in _tien(r.get("chua_thue"))):
            d += 1
        if d:
            ung.append((d, r))
    if not ung:
        return None, "không khớp hóa đơn nào đã tải"
    ung.sort(key=lambda x: -x[0])
    if ung[0][0] < 2 or (len(ung) > 1 and ung[1][0] == ung[0][0]):
        return None, "khớp chưa chắc chắn"
    return ung[0][1], ung[0][0]


def lay_email(host, user, pw, thu_muc, ngay=60, log=print):
    """Tải file đính kèm PDF/XML/ZIP trong `ngay` ngày gần đây về thu_muc. Trả số file mới."""
    os.makedirs(thu_muc, exist_ok=True)
    m = imaplib.IMAP4_SSL(host, 993, timeout=60)
    m.login(user, pw)
    moi = 0
    try:
        hops = ["INBOX"]
        try:
            for x in m.list()[1] or []:
                ten = x.decode(errors="ignore").split(' "/" ')[-1].strip('"')
                if re.search(r"hóa đơn|hoa don|invoice|einvoice|hddt", ten, re.I):
                    hops.append(ten)
        except Exception:
            pass
        tu = (datetime.now() - timedelta(days=ngay)).strftime("%d-%b-%Y")
        for hop in hops:
            if m.select(f'"{hop}"', readonly=True)[0] != "OK":
                continue
            _, ids = m.search(None, f"(SINCE {tu})")
            ids = ids[0].split()
            log(f"  {hop}: {len(ids)} thư từ {tu}")
            for i in ids:
                _, dl = m.fetch(i, "(BODYSTRUCTURE)")
                if not re.search(rb'"(application|text)"\s+"(pdf|xml|zip|octet-stream|x-zip-compressed)"', dl[0] or b"", re.I) \
                        and b"attachment" not in (dl[0] or b"").lower():
                    continue
                _, dl = m.fetch(i, "(RFC822)")
                msg = email.message_from_bytes(dl[0][1])
                for part in msg.walk():
                    fn = part.get_filename()
                    if not fn:
                        continue
                    fn = "".join((b.decode(c or "utf-8", "ignore") if isinstance(b, bytes) else b) for b, c in decode_header(fn))
                    if not re.search(r"\.(pdf|xml|zip)$", fn, re.I):
                        continue
                    fn = re.sub(r'[\\/:*?"<>|]', "_", fn)
                    dich = os.path.join(thu_muc, f"{i.decode()}_{fn}")
                    if os.path.exists(dich):
                        continue
                    open(dich, "wb").write(part.get_payload(decode=True) or b"")
                    moi += 1
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return moi


def imap_host(addr):
    d = addr.split("@")[-1].lower()
    if d in ("gmail.com", "googlemail.com"):
        return "imap.gmail.com"
    if d in ("outlook.com", "hotmail.com", "live.com", "msn.com") or d.endswith("onmicrosoft.com"):
        return "outlook.office365.com"
    if d.startswith("yahoo."):
        return "imap.mail.yahoo.com"
    return "imap." + d


def giai_zip(thu_muc):
    """Bung các file zip đính kèm (thường chứa PDF + XML)."""
    for f in os.listdir(thu_muc):
        p = os.path.join(thu_muc, f)
        if f.lower().endswith(".zip") and not os.path.exists(p + ".ok"):
            try:
                with zipfile.ZipFile(p) as z:
                    for n in z.namelist():
                        if re.search(r"\.(pdf|xml)$", n, re.I):
                            dich = os.path.join(thu_muc, f[:-4] + "__" + re.sub(r'[\\/:*?"<>|]', "_", os.path.basename(n)))
                            with z.open(n) as a, open(dich, "wb") as b:
                                shutil.copyfileobj(a, b)
                open(p + ".ok", "w").close()
            except Exception:
                pass
