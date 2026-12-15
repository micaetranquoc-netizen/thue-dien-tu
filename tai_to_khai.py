"""Tải tờ khai & giấy nộp tiền từ thuedientu.gdt.gov.vn (eTax doanh nghiệp).
Tự đăng nhập + tự giải captcha ảnh (ddddocr), mở trang tra cứu, lọc theo ngày, tải mọi file.
Nếu không tự tìm được menu/ô nhập: script dừng, bạn bấm tay tới trang kết quả rồi Enter -> script tải hết.

  pip install playwright ddddocr && playwright install chromium
  python tai_to_khai.py -u 0101234567-QL --tu 01/01/2026 --den 30/11/2026 --loai tokhai gnt
"""
import argparse, getpass, os, re, time
import ddddocr
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

URL = "https://thuedientu.gdt.gov.vn/etaxnnt/Request"
ocr = ddddocr.DdddOcr(show_ad=False)

MENU = {  # loại -> (menu cha, menu con) theo chữ hiển thị trên eTax
    "tokhai": (["Tra cứu", "Khai thuế"], ["Tra cứu tờ khai"]),
    "gnt": (["Tra cứu", "Nộp thuế"], ["Tra cứu chứng từ", "Tra cứu giấy nộp tiền", "Tra cứu GNT"]),
}


def frames(page):
    return [page.main_frame] + [f for f in page.frames if f != page.main_frame]


def click_text(page, texts, timeout=4000):
    for t in texts:
        for f in frames(page):
            loc = f.get_by_text(t, exact=False)
            try:
                if loc.count():
                    loc.first.click(timeout=timeout)
                    page.wait_for_timeout(1500)
                    return True
            except Exception:
                pass
    return False


def find(page, selector):
    for f in frames(page):
        loc = f.locator(selector)
        if loc.count() and loc.first.is_visible():
            return loc.first
    return None


def login(page, user, pwd, tries=6):
    page.goto(URL, wait_until="domcontentloaded")
    click_text(page, ["Doanh nghiệp", "Người nộp thuế là tổ chức"])
    click_text(page, ["Đăng nhập"])
    for i in range(tries):
        u, p = find(page, "input[type=text]:visible"), find(page, "input[type=password]:visible")
        img = find(page, "img[src*='aptcha' i], img[src*='safecode' i], img[id*='aptcha' i], img[src*='verif' i]")
        if not (u and p):
            print("Không thấy form đăng nhập -> coi như đã đăng nhập sẵn (phiên cũ)")
            return
        u.fill(user); p.fill(pwd)
        if img:
            code = ocr.classification(img.screenshot())
            cap = find(page, "input[name*='code' i]:visible, input[id*='code' i]:visible, "
                             "input[name*='aptcha' i]:visible, input[placeholder*='mã' i]:visible")
            if cap:
                cap.fill(code)
            print(f"Captcha đoán: {code}")
        btn = find(page, "input[type=submit]:visible, button[type=submit]:visible, "
                         "input[value*='Đăng nhập']:visible, button:has-text('Đăng nhập')")
        (btn.click() if btn else p.press("Enter"))
        page.wait_for_timeout(3000)
        if find(page, "input[type=password]:visible") is None:
            print("Đăng nhập OK"); return
        print(f"Lần {i+1} chưa được, thử lại..."); 
        if img: img.click()  # đổi captcha
    input("Không tự đăng nhập được. Hãy đăng nhập tay trên trình duyệt rồi nhấn Enter...")


def dien_ngay(page, tu, den):
    """Điền vào 2 ô ngày đầu tiên (dd/mm/yyyy) trên form tra cứu."""
    for f in frames(page):
        dates = [d for d in f.locator("input[type=text]:visible").all()
                 if re.search(r"ngay|date|tu|den|from|to", (d.get_attribute("name") or "") +
                              (d.get_attribute("id") or ""), re.I)]
        if len(dates) >= 2:
            for d, v in zip(dates[:2], (tu, den)):
                d.fill(""); d.type(v)
            return True
    return False


def tai_ket_qua(page, out, prefix):
    os.makedirs(out, exist_ok=True)
    n = trang = 0
    while True:
        trang += 1
        links = []
        for f in frames(page):
            links += f.locator("a:visible, img[onclick]:visible, input[type=button]:visible").filter(
                has_text=re.compile(r"tải|download|\.xml|\.pdf|xem", re.I)).all()
            links += f.locator("a[href*='download' i]:visible, a[onclick*='download' i]:visible, "
                               "a[onclick*='taiTK' i]:visible, img[title*='Tải' i]:visible").all()
        seen = set()
        for l in links:
            key = id(l)
            if key in seen: continue
            seen.add(key)
            try:
                with page.expect_download(timeout=15000) as dl:
                    l.click()
                d = dl.value
                fp = os.path.join(out, f"{prefix}_{d.suggested_filename}")
                if not os.path.exists(fp):
                    d.save_as(fp); n += 1; print("  ", os.path.basename(fp))
            except PWTimeout:
                pass
            except Exception as e:
                print("   lỗi:", e)
        if not click_text(page, ["Trang sau", "Sau", ">>", "›"], timeout=2000) or trang > 200:
            break
    print(f"Tải {n} file -> {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-u", "--user", required=True, help="Tài khoản eTax (vd MST-QL)")
    ap.add_argument("-p", "--password")
    ap.add_argument("--tu", required=True); ap.add_argument("--den", required=True)
    ap.add_argument("--loai", nargs="+", choices=list(MENU), default=list(MENU))
    ap.add_argument("--out", default="to_khai")
    ap.add_argument("--an", action="store_true", help="chạy ẩn trình duyệt")
    a = ap.parse_args()
    pwd = a.password or getpass.getpass("Mật khẩu eTax: ")
    run(a, pwd)


def run(a, pwd):

    with sync_playwright() as pw:
        prof = getattr(a, "profile", None)
        br = page = None
        # Ưu tiên Edge/Chrome có sẵn trên Windows -> không cần tải trình duyệt riêng
        for ch in ("msedge", "chrome", None):
            try:
                kw = {"headless": a.an, **({"channel": ch} if ch else {})}
                if prof:  # giữ cookie/phiên đăng nhập giữa các lần chạy
                    br = pw.chromium.launch_persistent_context(prof, accept_downloads=True,
                                                               ignore_https_errors=True, **kw)
                    page = br.pages[0] if br.pages else br.new_page()
                else:
                    br = pw.chromium.launch(**kw)
                    page = br.new_context(accept_downloads=True, ignore_https_errors=True).new_page()
                break
            except Exception as e:
                print(f"Không mở được trình duyệt {ch or 'chromium'}: {str(e).splitlines()[0]}")
        if page is None:
            raise RuntimeError("Không tìm thấy Microsoft Edge hoặc Google Chrome trên máy")
        login(page, a.user, pwd)
        for loai in a.loai:
            cha, con = MENU[loai]
            print(f"== {loai} ==")
            ok = click_text(page, cha) and click_text(page, con)
            ok = ok and dien_ngay(page, a.tu, a.den) and click_text(page, ["Tra cứu", "Tìm kiếm"])
            if not ok:
                input(f"Hãy tự mở trang kết quả '{con[0]}' (đã lọc ngày) trên trình duyệt rồi nhấn Enter...")
            page.wait_for_timeout(3000)
            tai_ket_qua(page, os.path.join(a.out, loai), loai)
        br.close()


if __name__ == "__main__":
    main()
