"""Dữ liệu 'Xem hóa đơn' (JSON) trên cổng thuế -> XML theo cấu trúc TT78, để lập bảng kê / xem / in cho HĐ cổng không cho xuất XML.
Đây là bản DỰNG LẠI, không có chữ ký số, không thay thế XML gốc -> để riêng thư mục chi_tiet_cong."""
import os
import re
import xml.etree.ElementTree as ET

THU_MUC = "chi_tiet_cong"
NGUON = "HDMAX dựng từ màn hình Xem hóa đơn trên cổng thuế"


def _s(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(int(v)) if v == int(v) else f"{v:.10f}".rstrip("0")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v)).strip()


def _tsuat(lt, ts):
    lt = _s(lt)
    if lt:
        return lt
    if isinstance(ts, (int, float)):
        return _s(round(ts * 100, 2) if ts < 1 else ts) + "%"
    return _s(ts)


def _them(cha, *ds):
    for ten, v in ds:
        v = _s(v)
        if v:
            ET.SubElement(cha, ten).text = v


def dung_xml(j, ngay, nguon=NGUON):
    """j: JSON chi tiết; ngay: hàm đổi tdlap (UTC) -> YYYY-MM-DD giờ VN. Trả bytes hoặc None nếu không có dòng hàng."""
    hang = j.get("hdhhdvu") or []
    if not hang or not j.get("nbmst") or j.get("shdon") is None:
        return None
    g = ET.Element("HDon")
    dl = ET.SubElement(g, "DLHDon")
    tc, nd = ET.SubElement(dl, "TTChung"), ET.SubElement(dl, "NDHDon")
    _them(tc, ("THDon", j.get("thdon")), ("KHMSHDon", j.get("khmshdon")), ("KHHDon", j.get("khhdon")), ("SHDon", j.get("shdon")),
          ("NLap", ngay(j.get("tdlap"))), ("DVTTe", j.get("dvtte")), ("HTTToan", j.get("thtttoan") or j.get("htttoan")))
    nb, nm = ET.SubElement(nd, "NBan"), ET.SubElement(nd, "NMua")
    _them(nb, ("Ten", j.get("nbten")), ("MST", j.get("nbmst")), ("DChi", j.get("nbdchi")), ("SDThoai", j.get("nbsdthoai")),
          ("STKNHang", j.get("nbstkhoan")), ("TNHang", j.get("nbtnhang")))
    _them(nm, ("Ten", j.get("nmten")), ("MST", j.get("nmmst")), ("DChi", j.get("nmdchi")), ("HVTNMHang", j.get("nmtnmua")),
          ("STKNHang", j.get("nmstkhoan")))
    ds = ET.SubElement(nd, "DSHHDVu")
    for i, h in enumerate(sorted(hang, key=lambda h: (h.get("sxep") or h.get("stt") or 0) if isinstance(h.get("sxep") or h.get("stt") or 0, (int, float)) else 0), 1):
        e = ET.SubElement(ds, "HHDVu")
        _them(e, ("TChat", h.get("tchat")), ("STT", h.get("stt") or i), ("MHHDVu", h.get("mhhdvu")), ("THHDVu", h.get("ten")), ("DVTinh", h.get("dvtinh")),
              ("SLuong", h.get("sluong")), ("DGia", h.get("dgia")), ("TLCKhau", h.get("tlckhau")), ("STCKhau", h.get("stckhau")),
              ("ThTien", h.get("thtien") if h.get("thtien") is not None else h.get("thtcthue")), ("TSuat", _tsuat(h.get("ltsuat"), h.get("tsuat"))), ("TThue", h.get("tthue")))
    tt = ET.SubElement(nd, "TToan")
    lt = ET.SubElement(tt, "THTTLTSuat")
    for x in j.get("thttltsuat") or []:
        _them(ET.SubElement(lt, "LTSuat"), ("TSuat", x.get("tsuat")), ("ThTien", x.get("thtien")), ("TThue", x.get("tthue")))
    _them(tt, ("TgTCThue", j.get("tgtcthue")), ("TgTThue", j.get("tgtthue")), ("TTCKTMai", j.get("ttcktmai")), ("TgTPhi", j.get("tgtphi")),
          ("TgTTTBSo", j.get("tgtttbso")), ("TgTTTBChu", j.get("tgtttbchu")))
    _them(g, ("MCCQT", j.get("mhdon") if len(str(j.get("mhdon") or "")) >= 20 else None), ("NguonDung", nguon))
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(g, encoding="utf-8")


def luu(j, xml_dir, ten, ngay, thu_muc=THU_MUC, nguon=NGUON):
    b = dung_xml(j, ngay, nguon)
    if not b:
        return False
    d = os.path.join(xml_dir, thu_muc)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, ten + ".xml"), "wb") as f:
        f.write(b)
    return True
