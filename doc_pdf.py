"""Đọc bảng hàng hóa trong PDF hóa đơn gốc -> dùng cho HĐ không có XML / XML không có tên hàng (thường là HĐ không mã).
Kết quả lưu riêng ở xml_<loai>/chi_tiet_pdf, có đối chiếu tổng thành tiền với số trên cổng thuế."""
import glob
import json
import os
import re
import zipfile

THU_MUC = "chi_tiet_pdf"
NGUON = "HDMAX đọc từ PDF hóa đơn gốc"
LECH = " – LỆCH TỔNG, cần kiểm tra"
COT = [("stt", r"^stt\b|^no\b|^số tt|^tt$"), ("ma", r"^mã (hàng|phụ tùng|vật tư|sản phẩm|sp|hh|vt|số)|part number|item code"),
       ("tsuat", r"thuế\s*suất|vat rate|^%\s*(thuế|vat|gtgt)|tax rate"), ("tthue", r"^tiền\s*thuế|vat amount"),
       ("ck", r"^(tiền )?chiết khấu|^tiền ck|discount"), ("tt", r"thành\s*tiền|^amount"),
       ("dg", r"đơn\s*giá|unit price"), ("sl", r"số\s*lượng|quantity|^sl$"), ("dvt", r"đơn\s*vị|đvt|^unit|^uom"),
       ("ten", r"tên hàng|tên sản phẩm|hàng hóa|dịch vụ|nội dung|diễn giải|description")]
HET = re.compile(r"^\W*(tổng|cộng|thuế suất|tiền thuế|số tiền|tiền (hàng|thanh toán)|thành tiền (chưa|trước|sau)|tỷ giá|total|sub ?total|vat rate|bằng chữ)", re.I)


def _cot(hang):
    """Dòng tiêu đề -> {tên cột: (từ, đến)}; None nếu không phải tiêu đề."""
    co = [i for i, c in enumerate(hang) if (c or "").strip()]
    kq = {}
    for n, i in enumerate(co):
        t = re.sub(r"\s+", " ", hang[i]).strip().lower()
        if len(t) > 90:
            return None
        for ten, rx in COT:
            if re.search(rx, t):
                if ten == "tt" and re.search(r"sau thuế|gồm thuế|có thuế", t) and "chưa" not in t:
                    break
                if ten not in kq:
                    kq[ten] = (i, co[n + 1] if n + 1 < len(co) else len(hang))
                break
    return kq if "ten" in kq and len(kq) >= 3 and ("tt" in kq or "sl" in kq) else None


def _lay(hang, cot, ten):
    if ten not in cot:
        return ""
    a, b = cot[ten]
    return "\n".join(c.strip() for c in hang[a:b] if c and c.strip())


def _tach(trang, o, cot, hang):
    """Một ô chứa nhiều dòng hàng (bảng không kẻ ngang): tách theo vị trí của cột STT / thành tiền."""
    def dong(ten):  # các dòng chữ trong ô, kèm tọa độ giữa dòng
        if ten not in cot:
            return []
        a, b = cot[ten]
        kq = []
        for bb in [x for x in o[a:b] if x]:
            for w in trang.crop(bb, strict=False).extract_text_lines(strip=True, return_chars=False):
                kq.append(((w["top"] + w["bottom"]) / 2, w["text"]))
        return sorted(kq)
    moc = dong("stt")
    if len(moc) < 2 or not all(re.fullmatch(r"\d+", t) for _, t in moc):
        moc = dong("tt") or dong("sl")
    if len(moc) < 2:
        return [hang]
    kq = [[""] * len(hang) for _ in moc]
    ys = [y for y, _ in moc]
    for ten in cot:
        ds = dong(ten)
        # chữ xuống dòng: canh trên -> thuộc mốc phía trên; canh giữa -> mốc gần nhất
        tren = ds and abs(ds[0][0] - ys[0]) < 3
        for y, t in ds:
            if len(ds) == len(ys):
                k = ds.index((y, t))
            elif tren:
                k = max([i for i, v in enumerate(ys) if v <= y + 3], default=0)
            else:
                k = min(range(len(ys)), key=lambda i: abs(ys[i] - y))
            i = cot[ten][0]
            kq[k][i] = (kq[k][i] + " " + t).strip()
    return kq


def doc_bang(f, toi_da=40):
    """-> list dict chữ thô {stt, ma, ten, dvt, sl, dg, ck, tt, tsuat, tthue}."""
    import logging
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    import pdfplumber
    kq, cot, rong = [], None, 0
    with pdfplumber.open(f) as d:
        for trang in d.pages[:toi_da]:
            for bang in trang.find_tables():
                hangs = bang.extract()
                i0 = next((i for i, h in enumerate(hangs) if _cot(h)), None)
                if i0 is not None:
                    cot, rong = _cot(hangs[i0]), len(hangs[i0])
                elif not cot or len(hangs[0]) != rong:
                    continue
                for h, o in list(zip(hangs, bang.rows))[0 if i0 is None else i0 + 1:]:
                    dau = next((c for c in h if c and c.strip()), "")
                    if not dau:
                        continue
                    ten = _lay(h, cot, "ten")
                    if HET.search(dau) or not _lay(h, cot, "stt") and any(re.match(r"(tổng|cộng)\b", (c or "").strip(), re.I) for c in h):
                        break
                    if re.fullmatch(r"\(?\s*(\d{1,2}|[A-Za-z])\s*\)?", ten):  # dòng đánh số cột (1) (2) (3)…
                        continue
                    nhieu = max(len(_lay(h, cot, "stt").split("\n")), len(_lay(h, cot, "tt").split("\n"))) > 1
                    for x in (_tach(trang, o.cells, cot, h) if nhieu else [h]):
                        r = {k: re.sub(r"\s+", " ", _lay(x, cot, k)).strip() for k, _ in COT}
                        so = any(re.search(r"\d", r[k]) for k in ("sl", "dg", "tt"))
                        if not so and not r["stt"] and kq and r["ten"]:  # tên hàng tràn xuống dòng dưới
                            kq[-1]["ten"] += " " + r["ten"]
                        elif r["ten"] or so:
                            kq.append(r)
    return kq


def _so(s, kieu):
    """kieu 'vn': 1.234,5 – 'en': 1,234.5"""
    s = re.sub(r"[^\d.,()\-]", "", s or "")
    am = s.startswith("-") or s.startswith("(")
    s = s.strip("()-")
    s = s.replace(".", "").replace(",", ".") if kieu == "vn" else s.replace(",", "")
    try:
        return -float(s) if am else float(s)
    except ValueError:
        return None


def hang_hoa(f, x):
    """x: dòng danh sách HĐ trên cổng. Trả (hdhhdvu, khớp tổng?) – ([], False) nếu không đọc được."""
    tho = doc_bang(f)
    if not any(r["ten"] for r in tho):
        return [], False
    dich = [v for v in (x.get("tgtcthue"), x.get("tgtttbso")) if isinstance(v, (int, float)) and v]
    ung = []
    for kieu in ("vn", "en"):  # dấu nghìn/thập phân khác nhau theo nhà cung cấp -> chọn kiểu khớp SL × đơn giá và khớp tổng
        ds, dung, tong = [], 0, 0
        for i, r in enumerate(tho, 1):
            sl, dg, tt, ck = (_so(r[k], kieu) for k in ("sl", "dg", "tt", "ck"))
            if None not in (sl, dg, tt) and abs(abs(sl * dg) - abs(tt) - abs(ck or 0)) <= max(2, abs(tt) * 0.005) or \
                    None not in (sl, dg, tt) and abs(abs(sl * dg) - abs(tt)) <= max(2, abs(tt) * 0.005):
                dung += 1
            giam = "chiết khấu" in r["ten"].lower()
            tong += -abs(tt or 0) if giam else (tt or 0)
            ts = re.sub(r"[\s\\/\-]", "", r["tsuat"])
            ds.append({"stt": int(r["stt"]) if r["stt"].isdigit() else i, "tchat": 3 if giam else 4 if tt is None and sl is None else 1,
                       "mhhdvu": r["ma"], "ten": r["ten"], "dvtinh": r["dvt"], "sluong": sl, "dgia": dg, "stckhau": ck,
                       "thtien": tt, "ltsuat": (ts + "%" if re.fullmatch(r"[\d.,]+", ts) else ts).replace(",", "."), "tthue": _so(r["tthue"], kieu)})
        khop = any(abs(abs(tong) - abs(v)) <= max(len(ds), 2) for v in dich)
        ung.append((khop, dung, kieu == "vn", ds))
    khop, _, _, ds = max(ung, key=lambda u: u[:3])
    t, g = x.get("tgtthue"), x.get("tgtcthue")
    if isinstance(t, (int, float)) and g and not any(h["ltsuat"] for h in ds):  # PDF ghi thuế suất ở chân -> suy từ tổng thuế
        p = next((p for p in (5, 8, 10) if abs(abs(t) - abs(g) * p / 100) <= max(len(ds), 2)), None)
        for h in ds:
            h["ltsuat"] = f"{p}%" if p else ""
    return ds, khop


def _co_ten(duong_dan):
    from bang_ke import doc_xml
    try:
        if duong_dan.endswith(".zip"):
            with zipfile.ZipFile(duong_dan) as z:
                bs = [z.read(n) for n in z.namelist() if n.lower().endswith(".xml")]
        else:
            bs = [open(duong_dan, "rb").read()]
        return any(r["Tên hàng"] for b in bs for r in doc_xml(b, ""))
    except Exception:
        return False


def bu(ds, xml_dir, ngay, bao=lambda i, n: None):
    """HĐ có PDF gốc nhưng XML/chi tiết trên cổng không có tên hàng -> đọc từ PDF. Trả số HĐ mới có hàng hóa."""
    import ct_cong
    goc = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(glob.escape(xml_dir), "pdf_goc", "*.pdf"))}
    if not goc:
        return 0
    nho_p = os.path.join(xml_dir, "pdf_goc", "_da_doc.json")
    try:
        nho = json.load(open(nho_p, encoding="utf-8"))
    except Exception:
        nho = {}
    can = []
    for x in ds:
        ten = f"{x.get('nbmst')}_{x.get('khmshdon')}{x.get('khhdon')}_{x.get('shdon')}"
        p = goc.get(ten)
        if not p or nho.get(ten) == os.path.getmtime(p):  # PDF này đã xét rồi
            continue
        if any(os.path.exists(q) and _co_ten(q) for q in (os.path.join(xml_dir, ten + ".zip"), os.path.join(xml_dir, ct_cong.THU_MUC, ten + ".xml"))):
            continue
        can.append((ten, p, x))
    if not can:
        return 0
    print(f"Đọc tên hàng từ PDF gốc cho {len(can)} HĐ mà XML không có")
    moi, lech, hong = 0, [], []
    try:
        for i, (ten, p, x) in enumerate(can, 1):
            bao(i, len(can))
            try:
                hang, khop = hang_hoa(p, x)
            except ImportError as e:
                print(f"  thiếu bộ đọc PDF: {e}")
                return moi
            except Exception as e:
                hang, khop = [], False
                print(f"  {ten}: {type(e).__name__} {str(e)[:80]}")
            if hang and ct_cong.luu({**x, "hdhhdvu": hang}, xml_dir, ten, ngay, THU_MUC, NGUON + ("" if khop else LECH)):
                moi += 1
                if not khop:
                    lech.append(ten)
            else:
                hong.append(ten)
            nho[ten] = os.path.getmtime(p)
    finally:
        with open(nho_p, "w", encoding="utf-8") as g:
            json.dump(nho, g)
    print(f"  đọc được {moi}/{len(can)} HĐ")
    for nhan, l in (("tổng hàng không khớp số trên cổng, cần xem lại", lech), ("không đọc được bảng hàng (PDF ảnh scan hoặc bảng không kẻ khung)", hong)):
        if l:
            print(f"  {len(l)} HĐ {nhan}: {', '.join(l[:5])}{' …' if len(l) > 5 else ''}")
    return moi
