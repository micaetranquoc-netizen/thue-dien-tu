"""Dựng bản thể hiện (HTML / PDF) của hóa đơn điện tử từ XML (TT78/2021).
Chỉ hiển thị lại đúng dữ liệu trong XML; ghi chú rõ đây không phải bản PDF của nhà cung cấp."""
import html, os, re, zipfile
import xml.etree.ElementTree as ET

from bang_ke import _strip_ns, _t, _num


def _xml_bytes(path):
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            xs = [(n, z.read(n)) for n in z.namelist() if n.lower().endswith(".xml")]
        return max(xs, key=lambda t: (b"DLHDon" in t[1], len(t[1])))[1] if xs else b""
    return open(path, "rb").read()


def _so(v, le=0):
    n = _num(v) if isinstance(v, str) else v
    if n is None:
        return html.escape(v or "") if isinstance(v, str) else ""
    s = f"{n:,.{le}f}" if le or n != int(n) else f"{int(n):,}"
    if le and "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(",", "#").replace(".", ",").replace("#", ".")


def _ngay(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    return f"Ngày {m[3]} tháng {m[2]} năm {m[1]}" if m else html.escape(s or "")


def doc(path):
    root = _strip_ns(ET.fromstring(_xml_bytes(path)))
    dl = root if root.tag == "DLHDon" else root.find(".//DLHDon")
    tc, nd = dl.find("TTChung"), dl.find("NDHDon")
    nb, nm, tt = nd.find("NBan"), nd.find("NMua"), nd.find("TToan")
    items = []
    for it in nd.findall("./DSHHDVu/HHDVu"):
        items.append({k: _t(it, k) for k in ("STT", "TChat", "MHHDVu", "THHDVu", "DVTinh", "SLuong", "DGia",
                                               "TLCKhau", "STCKhau", "ThTien", "TSuat")})
    thue_ts = [{k: _t(x, k) for k in ("TSuat", "ThTien", "TThue")} for x in (tt.findall(".//LTSuat") if tt is not None else [])]
    ky = root.find(".//X509SubjectName")
    tg_ky = root.find(".//SigningTime")
    return {
        "ten_hd": _t(tc, "THDon") or "HÓA ĐƠN GIÁ TRỊ GIA TĂNG", "mau": _t(tc, "KHMSHDon"), "kh": _t(tc, "KHHDon"),
        "so": _t(tc, "SHDon"), "ngay": _t(tc, "NLap"), "tien_te": _t(tc, "DVTTe") or "VND",
        "httt": _t(tc, "HTTToan") or _t(nm, "HTTToan"), "mccqt": _t(root, ".//MCCQT"),
        "ban": {k: _t(nb, k) for k in ("Ten", "MST", "DChi", "SDThoai", "DCTDTu", "STKNHang", "TNHang")},
        "mua": {k: _t(nm, k) for k in ("Ten", "HVTNMHang", "MST", "DChi", "SDThoai", "DCTDTu", "STKNHang", "MKHang")},
        "items": items, "thue_ts": thue_ts,
        "tong": {k: _t(tt, k) for k in ("TgTCThue", "TgTThue", "TTCKTMai", "TgTTTBSo", "TgTTTBChu", "TgTPhi")},
        "dung": _t(root, ".//NguonDung"),
        "nguoi_ky": (ky.text or "") if ky is not None else "", "ngay_ky": (tg_ky.text or "") if tg_ky is not None else "",
    }


CSS = """body{font-family:'Times New Roman',serif;font-size:13px;color:#000;margin:0;background:#eee}
.page{width:794px;min-height:1050px;margin:12px auto;background:#fff;padding:28px 34px;box-sizing:border-box;border:1px solid #ccc}
h1{font-size:20px;color:#b00;text-align:center;margin:4px 0}.c{text-align:center}.r{text-align:right}
.hd{display:flex;justify-content:space-between;align-items:flex-start}.kh{font-size:12px;line-height:1.6}
.blk{border-top:1px solid #999;padding:6px 0;line-height:1.7}.lbl{display:inline-block;min-width:150px}
table{width:100%;border-collapse:collapse;margin-top:6px}th,td{border:1px solid #777;padding:3px 5px;vertical-align:top}
th{background:#f3f3f3;font-size:12px}.sum td{font-weight:bold}.ky{display:flex;justify-content:space-between;margin-top:18px}
.ky>div{width:45%;text-align:center}.sig{border:1px solid #2a8a2a;color:#2a8a2a;padding:6px;margin-top:6px;font-size:11px;text-align:left}
.note{margin-top:16px;font-size:10.5px;color:#666;border-top:1px dashed #aaa;padding-top:6px}
@media print{body{background:#fff}.page{border:0;margin:0}}"""


def html_hd(path):
    d = doc(path)
    e = lambda s: html.escape(s or "")
    b, m, t = d["ban"], d["mua"], d["tong"]
    rows = ""
    for i, it in enumerate(d["items"], 1):
        tchat = {"2": " (Khuyến mại)", "3": " (Chiết khấu)", "4": ""}.get(it["TChat"], "")
        rows += (f"<tr><td class=c>{e(it['STT']) or i}</td><td>{e(it['MHHDVu'])}</td><td>{e(it['THHDVu'])}{tchat}</td>"
                 f"<td class=c>{e(it['DVTinh'])}</td><td class=r>{_so(it['SLuong'], 4)}</td><td class=r>{_so(it['DGia'], 4)}</td>"
                 f"<td class=r>{_so(it['STCKhau'])}</td><td class=c>{e(it['TSuat'])}</td><td class=r>{_so(it['ThTien'])}</td></tr>")
    ts = "".join(f"<tr><td colspan=6 class=r>Thuế suất {e(x['TSuat'])}: tiền chịu thuế {_so(x['ThTien'])}</td>"
                 f"<td colspan=3 class=r>Tiền thuế: {_so(x['TThue'])}</td></tr>" for x in d["thue_ts"]) if len(d["thue_ts"]) > 1 else ""
    nguoi_ky = re.sub(r".*CN=([^,]+).*", r"\1", d["nguoi_ky"]) if d["nguoi_ky"] else ""
    ngay_ky = d["ngay_ky"][:19].replace("T", " ")
    ck = f"<tr class=sum><td colspan=8 class=r>Chiết khấu thương mại</td><td class=r>{_so(t['TTCKTMai'])}</td></tr>" if _num(t["TTCKTMai"] or "") else ""
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>HĐ {e(d['kh'])}-{e(d['so'])}</title><style>{CSS}</style></head><body><div class=page>
<div class=hd><div style="width:25%"></div><div style="width:50%"><h1>{e(d['ten_hd']).upper()}</h1>
<div class=c><i>(Bản thể hiện của hóa đơn điện tử)</i><br>{_ngay(d['ngay'])}</div>
{f"<div class=c>Mã của CQT: <b>{e(d['mccqt'])}</b></div>" if d['mccqt'] else ""}</div>
<div class=kh style="width:25%">Ký hiệu: <b>{e(d['mau'])}{e(d['kh'])}</b><br>Số: <b style="color:#b00">{e(d['so'])}</b></div></div>
<div class=blk><span class=lbl>Đơn vị bán hàng:</span><b>{e(b['Ten'])}</b><br><span class=lbl>Mã số thuế:</span>{e(b['MST'])}<br>
<span class=lbl>Địa chỉ:</span>{e(b['DChi'])}{f"<br><span class=lbl>Điện thoại:</span>{e(b['SDThoai'])}" if b['SDThoai'] else ""}
{f"<br><span class=lbl>Số tài khoản:</span>{e(b['STKNHang'])} {e(b['TNHang'])}" if b['STKNHang'] else ""}</div>
<div class=blk>{f"<span class=lbl>Họ tên người mua:</span>{e(m['HVTNMHang'])}<br>" if m['HVTNMHang'] else ""}
<span class=lbl>Tên đơn vị:</span><b>{e(m['Ten'])}</b><br><span class=lbl>Mã số thuế:</span>{e(m['MST'])}<br>
<span class=lbl>Địa chỉ:</span>{e(m['DChi'])}<br><span class=lbl>Hình thức thanh toán:</span>{e(d['httt'])}
{f"&nbsp;&nbsp; Số tài khoản: {e(m['STKNHang'])}" if m['STKNHang'] else ""}</div>
<table><tr><th>STT</th><th>Mã hàng</th><th>Tên hàng hóa, dịch vụ</th><th>ĐVT</th><th>Số lượng</th><th>Đơn giá</th><th>Chiết khấu</th><th>Thuế suất</th><th>Thành tiền</th></tr>
{rows}{ck}
<tr class=sum><td colspan=8 class=r>Cộng tiền hàng</td><td class=r>{_so(t['TgTCThue'])}</td></tr>{ts}
<tr class=sum><td colspan=8 class=r>Tiền thuế GTGT</td><td class=r>{_so(t['TgTThue'])}</td></tr>
{f"<tr class=sum><td colspan=8 class=r>Phí khác</td><td class=r>{_so(t['TgTPhi'])}</td></tr>" if _num(t['TgTPhi'] or '') else ""}
<tr class=sum><td colspan=8 class=r>Tổng tiền thanh toán ({e(d['tien_te'])})</td><td class=r>{_so(t['TgTTTBSo'])}</td></tr>
<tr><td colspan=9>Số tiền viết bằng chữ: <i>{e(t['TgTTTBChu'])}</i></td></tr></table>
<div class=ky><div><b>Người mua hàng</b></div><div><b>Người bán hàng</b>
{f"<div class=sig>Ký bởi: {e(nguoi_ky)}<br>Ký ngày: {e(ngay_ky)}</div>" if nguoi_ky else ""}</div></div>
<div class=note>{"Bản dựng từ nội dung đọc trong PDF hóa đơn gốc; hãy đối chiếu với PDF gốc." if "PDF" in d["dung"] else "Bản dựng từ màn hình Xem hóa đơn trên cổng hoadondientu.gdt.gov.vn (hóa đơn này cổng không cho xuất XML)." if d["dung"] else f"Bản thể hiện do HDMAX dựng lại từ dữ liệu XML hóa đơn điện tử ({e(os.path.basename(path))}) tải từ cổng hoadondientu.gdt.gov.vn."}
Không phải bản PDF do nhà cung cấp dịch vụ hóa đơn phát hành; giá trị pháp lý thuộc về file XML gốc.</div>
</div></body></html>"""


def tao_pdf(ds, out_dir):
    """ds: list đường dẫn zip/xml -> tạo PDF (Edge headless). Trả list (src, pdf|None, lỗi)."""
    from playwright.sync_api import sync_playwright
    kq = []
    with sync_playwright() as pw:
        b = None
        for ch in ("msedge", "chrome", None):
            try:
                b = pw.chromium.launch(headless=True, **({"channel": ch} if ch else {}))
                break
            except Exception:
                pass
        if b is None:
            raise RuntimeError("Không mở được Edge để tạo PDF")
        p = b.new_page()
        for src in ds:
            thu_muc = out_dir(src) if callable(out_dir) else out_dir
            os.makedirs(thu_muc, exist_ok=True)
            fp = os.path.join(thu_muc, re.sub(r"\.(zip|xml)$", "", os.path.basename(src), flags=re.I) + ".pdf")
            try:
                if not os.path.exists(fp) or os.path.getmtime(fp) < os.path.getmtime(src):
                    p.set_content(html_hd(src).replace("background:#eee", "background:#fff"), wait_until="load")
                    p.pdf(path=fp, format="A4", print_background=True,
                          margin={"top": "8mm", "bottom": "8mm", "left": "6mm", "right": "6mm"})
                kq.append((src, fp, ""))
            except Exception as ex:
                kq.append((src, None, str(ex)))
        b.close()
    return kq
