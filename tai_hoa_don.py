"""Tải hóa đơn điện tử từ hoadondientu.gdt.gov.vn (tự giải captcha).
Ví dụ:
  python tai_hoa_don.py -u 0101234567 -p MATKHAU --tu 01/11/2026 --den 30/11/2026 --loai mua
"""
import argparse, calendar, csv, getpass, os, sys, time
from datetime import datetime, timedelta
import requests, urllib3
import captcha
from bang_ke import tao_bang_ke

urllib3.disable_warnings()
BASE = "https://hoadondientu.gdt.gov.vn:30000"
S = None


def new_session():
    """Phiên mới cho mỗi MST."""
    global S
    S = requests.Session()
    S.verify = False  # cổng GDT hay lỗi chuỗi chứng chỉ
    S.headers["User-Agent"] = "Mozilla/5.0"


new_session()


def login(user, pwd, tries=5):
    for i in range(tries):
        try:
            rc = S.get(f"{BASE}/captcha", timeout=30)
        except requests.RequestException as e:
            raise RuntimeError(f"Không kết nối được {BASE} ({e.__class__.__name__}). "
                               "Kiểm tra mạng/tường lửa/VPN, thử mở https://hoadondientu.gdt.gov.vn bằng trình duyệt.")
        if not rc.ok:
            print(f"Lấy captcha lỗi HTTP {rc.status_code}: {rc.text[:200]}")
            time.sleep(2)
            continue
        c = rc.json()
        code = captcha.solve(c["content"])
        print(f"Lần {i+1}: captcha = {code}")
        r = S.post(f"{BASE}/security-taxpayer/authenticate", timeout=30,
                   json={"username": user, "password": pwd, "cvalue": code, "ckey": c["key"]})
        try:
            ok = r.ok and "token" in r.json()
        except ValueError:
            ok = False
        if ok:
            S.headers["Authorization"] = "Bearer " + r.json()["token"]
            print(f"Đăng nhập OK (captcha: {code})")
            return
        print(f"Lần {i+1} lỗi HTTP {r.status_code}: {r.text[:300]}")
        if "mật khẩu" in r.text.lower() or "password" in r.text.lower():
            raise RuntimeError("Sai tên đăng nhập hoặc mật khẩu hóa đơn – sửa trong Quản lý MST.")
        time.sleep(1)
    raise RuntimeError("Đăng nhập hóa đơn thất bại (sai MK hoặc captcha).")


def thang(tu, den):
    """Cắt khoảng ngày thành từng tháng (cổng chỉ cho tìm tối đa 1 tháng)."""
    while tu <= den:
        cuoi = tu.replace(day=calendar.monthrange(tu.year, tu.month)[1])
        yield tu, min(cuoi, den)
        tu = cuoi + timedelta(days=1)


def lay_ds(path, tu, den, extra=""):
    q = f"tdlap=ge={tu:%d/%m/%Y}T00:00:00;tdlap=le={den:%d/%m/%Y}T23:59:59{extra}"
    state, out = None, []
    while True:
        p = {"sort": "tdlap:desc,khmshdon:asc,shdon:desc", "size": 50, "search": q}
        if state:
            p["state"] = state
        r = S.get(f"{BASE}/{path}", params=p, timeout=60)
        r.raise_for_status()
        j = r.json()
        out += j.get("datas", [])
        state = j.get("state")
        if not state or not j.get("datas"):
            return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-u", "--user", required=True, help="MST đăng nhập")
    ap.add_argument("-p", "--password")
    ap.add_argument("--tu", required=True, help="dd/mm/yyyy")
    ap.add_argument("--den", required=True, help="dd/mm/yyyy")
    ap.add_argument("--loai", choices=["ban", "mua"], default="mua")
    ap.add_argument("--out", default="hoa_don")
    ap.add_argument("--khong-xml", action="store_true", help="chỉ xuất danh sách CSV")
    a = ap.parse_args()
    pwd = a.password or getpass.getpass("Mật khẩu: ")
    run(a, pwd)


def run(a, pwd):
    tu, den = (datetime.strptime(x, "%d/%m/%Y") for x in (a.tu, a.den))
    if not getattr(a, "skip_login", False):
        new_session()
        login(a.user, pwd)

    # (đường dẫn danh sách, filter thêm, prefix export) — có mã CQT & máy tính tiền
    nguon = [("query", ""), ("sco-query", "")]
    if a.loai == "mua":
        nguon = [("query", ";ttxly==5"), ("query", ";ttxly==6"), ("sco-query", ";ttxly==8")]
    kind = "sold" if a.loai == "ban" else "purchase"

    ds = []
    for t1, t2 in thang(tu, den):
        for pre, ex in nguon:
            try:
                items = lay_ds(f"{pre}/invoices/{kind}", t1, t2, ex)
            except requests.HTTPError as e:
                print(f"  {pre}{ex} {t1:%m/%Y}: {e}")
                continue
            for it in items:
                it["_pre"] = pre
            ds += items
            print(f"  {t1:%m/%Y} {pre}{ex}: {len(items)} hóa đơn")

    os.makedirs(a.out, exist_ok=True)
    cols = ["nbmst", "nbten", "nmmst", "nmten", "khmshdon", "khhdon", "shdon", "tdlap",
            "tgtcthue", "tgtthue", "tgtttbso", "tthai"]
    csv_path = os.path.join(a.out, f"danh_sach_{a.loai}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(ds)
    print(f"Đã lưu {len(ds)} dòng -> {csv_path}")
    import json
    jp = os.path.join(a.out, f"danh_sach_{a.loai}.json")
    cu = json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else []
    key = lambda x: (x.get("nbmst"), x.get("khmshdon"), x.get("khhdon"), x.get("shdon"))
    gop = {key(x): x for x in cu}
    gop.update({key(x): x for x in ds})
    json.dump(list(gop.values()), open(jp, "w", encoding="utf-8"), ensure_ascii=False)
    if a.khong_xml:
        return

    xml_dir = os.path.join(a.out, f"xml_{a.loai}")
    os.makedirs(xml_dir, exist_ok=True)
    for i, it in enumerate(ds, 1):
        name = f"{it['nbmst']}_{it['khmshdon']}{it['khhdon']}_{it['shdon']}.zip"
        fp = os.path.join(xml_dir, name)
        if os.path.exists(fp):
            continue
        p = {k: it[k] for k in ("nbmst", "khhdon", "shdon", "khmshdon")}
        r = S.get(f"{BASE}/{it['_pre']}/invoices/export-xml", params=p, timeout=60)
        if r.ok and r.content[:2] == b"PK":
            open(fp, "wb").write(r.content)
            print(f"[{i}/{len(ds)}] {name}")
        else:
            print(f"[{i}/{len(ds)}] lỗi {name}: {r.status_code}")
        time.sleep(0.5)
    tao_bang_ke(xml_dir, os.path.join(a.out, f"bang_ke_chi_tiet_{a.loai}.xlsx"))


if __name__ == "__main__":
    main()
