"""Đọc XML hóa đơn (TT78) trong các file .zip/.xml -> bảng kê chi tiết hàng hóa (Excel).
Dùng: python bang_ke.py hoa_don/xml [-o bang_ke.xlsx]"""
import argparse, glob, os, re, sys, zipfile
import xml.etree.ElementTree as ET
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter


def _strip_ns(root):
    for e in root.iter():
        if isinstance(e.tag, str):
            e.tag = e.tag.split("}", 1)[-1]
    return root


def _t(node, path):
    if node is None:
        return ""
    x = node.find(path)
    return (x.text or "").strip() if x is not None and x.text else ""


def _num(s):
    s = (s or "").strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _ttkhac(item, name):
    """Lấy giá trị trong TTKhac/TTin theo TTruong (vd 'TThue' một số nhà cung cấp ghi)."""
    for tt in item.findall(".//TTin"):
        if _t(tt, "TTruong").lower() == name.lower():
            return _t(tt, "DLieu")
    return ""


def doc_xml(data, nguon):
    root = _strip_ns(ET.fromstring(data))
    dl = root if root.tag == "DLHDon" else root.find(".//DLHDon")
    if dl is None:
        return []
    tc, nd = dl.find("TTChung"), dl.find("NDHDon")
    nb, nm = nd.find("NBan") if nd is not None else None, nd.find("NMua") if nd is not None else None
    head = {
        "Mẫu số": _t(tc, "KHMSHDon"), "Ký hiệu": _t(tc, "KHHDon"), "Số HĐ": _t(tc, "SHDon"),
        "Ngày lập": _t(tc, "NLap"), "MST bán": _t(nb, "MST"), "Tên người bán": _t(nb, "Ten"),
        "MST mua": _t(nm, "MST"), "Tên người mua": _t(nm, "Ten") or _t(nm, "HVTNMHang"),
    }
    nd_ = _t(root, ".//NguonDung")
    nguon_dl = "XML" if not nd_ else "Cổng thuế" if "PDF" not in nd_ else "PDF gốc – lệch tổng, kiểm tra" if "LỆCH" in nd_ else "PDF gốc"
    rows = []
    for it in (nd.findall("./DSHHDVu/HHDVu") if nd is not None else []):
        thtien = _num(_t(it, "ThTien"))
        tsuat = _t(it, "TSuat")
        thue = _num(_t(it, "TThue")) or _num(_ttkhac(it, "TThue")) or _num(_ttkhac(it, "TienThue"))
        m = re.match(r"([\d.]+)%", tsuat)
        if thue is None and m and thtien is not None:
            thue = round(thtien * float(m.group(1)) / 100)
        tchat = _t(it, "TChat")
        if tchat == "3" or "chiết khấu" in _t(it, "THHDVu").lower():  # dòng chiết khấu -> âm
            thtien = -abs(thtien) if thtien else thtien
            thue = -abs(thue) if thue else thue
        rows.append({**head,
            "STT": _num(_t(it, "STT")), "Tính chất": {"1": "Hàng hóa", "2": "Khuyến mại",
                "3": "Chiết khấu", "4": "Ghi chú"}.get(tchat, tchat),
            "Mã hàng": _t(it, "MHHDVu"), "Tên hàng": _t(it, "THHDVu"), "ĐVT": _t(it, "DVTinh"),
            "Số lượng": _num(_t(it, "SLuong")), "Đơn giá": _num(_t(it, "DGia")),
            "Chiết khấu": _num(_t(it, "STCKhau")), "Thành tiền": thtien,
            "Thuế suất": tsuat, "Tiền thuế": thue,
            "Tổng TT HĐ": _num(_t(nd, "TToan/TgTTTBSo")), "File": nguon, "Nguồn": nguon_dl})
    return rows


def doc_thu_muc(src):
    files = [src] if os.path.isfile(src) else sorted(
        glob.glob(os.path.join(src, "**", "*.zip"), recursive=True) +
        glob.glob(os.path.join(src, "**", "*.xml"), recursive=True))
    rows, da, cho = [], set(), {}  # mỗi hóa đơn chỉ đọc 1 lần (zip và XML đã giải nén là cùng 1 HĐ)
    for f in files:
        try:
            if f.lower().endswith(".zip"):
                with zipfile.ZipFile(f) as z:
                    xs = [z.read(n) for n in z.namelist() if n.lower().endswith(".xml")]
            else:
                xs = [open(f, "rb").read()]
            for data in xs:
                r = doc_xml(data, os.path.basename(f))
                if not r:
                    continue
                k = (r[0]["MST bán"], r[0]["Mẫu số"], r[0]["Ký hiệu"], r[0]["Số HĐ"])
                if k in da:
                    continue
                if not any(x["Tên hàng"] for x in r):  # không có tên hàng -> ưu tiên chi tiết lấy từ cổng / PDF gốc nếu có
                    cho.setdefault(k, r)
                    continue
                da.add(k)
                rows += r
        except Exception as e:
            print(f"Bỏ qua {f}: {e}", file=sys.stderr)
    for k, r in cho.items():
        if k not in da:
            rows += r
    return rows


def xuat_excel(rows, out):
    wb = Workbook(); ws = wb.active; ws.title = "Chi tiết"
    cols = list(rows[0].keys()) if rows else ["(không có dữ liệu)"]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([r.get(k) for k in cols])
    for i, k in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(45, len(k) + 4))
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions

    # Sheet tổng hợp theo mã hàng
    tong = {}
    for r in rows:
        k = (r["Mã hàng"], r["Tên hàng"], r["ĐVT"])
        a = tong.setdefault(k, [0, 0, 0])
        a[0] += r["Số lượng"] or 0; a[1] += r["Thành tiền"] or 0; a[2] += r["Tiền thuế"] or 0
    ws2 = wb.create_sheet("Tổng theo mã hàng")
    ws2.append(["Mã hàng", "Tên hàng", "ĐVT", "Số lượng", "Thành tiền", "Tiền thuế"])
    for c in ws2[1]:
        c.font = Font(bold=True)
    for k, v in sorted(tong.items(), key=lambda x: (x[0][0], x[0][1])):
        ws2.append([*k, *v])
    for col, w in zip("ABCDEF", (15, 45, 8, 12, 16, 14)):
        ws2.column_dimensions[col].width = w
    wb.save(out)


def tao_bang_ke(src, out):
    rows = doc_thu_muc(src)
    xuat_excel(rows, out)
    print(f"Bảng kê: {len(rows)} dòng hàng -> {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="thư mục hoặc file .zip/.xml")
    ap.add_argument("-o", "--out", default="bang_ke_chi_tiet.xlsx")
    a = ap.parse_args()
    tao_bang_ke(a.src, a.out)
