"""Tải danh sách hồ sơ/tờ khai đã nộp từ dichvucong.gdt.gov.vn (Cổng dịch vụ công thuế, 2026).

Luồng: mở Edge (giữ phiên theo từng MST) -> đăng nhập "tài khoản Thuế điện tử"
(tên đăng nhập, mật khẩu, captcha ảnh đọc bằng OCR) -> Tra cứu hồ sơ (/tthc/tchs)
-> điền khoảng ngày + mã xác nhận -> đọc bảng kết quả (mọi trang) -> tải file đính kèm nếu có.
Không tự làm được bước nào thì hiện cửa sổ Edge và nhờ người dùng thao tác rồi bấm Gửi.

  python tai_to_khai.py -u 0101234567-QL --tu 01/01/2026 --den 30/11/2026
"""
import argparse, getpass, json, os, re, time
from dieu_khien import kiem_tra, tien_do, DungTai


class QuaDai(Exception):
    """Trang báo khoảng ngày tra cứu quá dài (vd không quá 30 ngày)."""
from datetime import datetime

import captcha

BASE = "https://dichvucong.gdt.gov.vn/tthc/"
DATA = os.environ.get("THUEDIENTU_DATA") or os.path.join(os.path.expanduser("~"), ".thuedientu")


class Dvc:
    def __init__(self, profile, an=True):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        args = ["--disable-blink-features=AutomationControlled"]
        if an:
            args.append("--window-position=-32000,-32000")
        self.ctx, last = None, None
        for ch in ("msedge", "chrome", None):
            try:
                self.ctx = self.pw.chromium.launch_persistent_context(
                    profile, headless=False, args=args, accept_downloads=True, locale="vi-VN",
                    viewport={"width": 1366, "height": 900}, **({"channel": ch} if ch else {}))
                break
            except Exception as e:
                last = e
        if not self.ctx:
            self.pw.stop()
            raise RuntimeError(f"Không mở được Edge/Chrome: {last}")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.hop_thoai = []  # nội dung các hộp alert() của trang (vd báo lỗi khoảng ngày)

        def _dlg(dl):
            self.hop_thoai.append(dl.message)
            try:
                dl.accept()
            except Exception:
                pass
        self.ctx.on("page", lambda pg: pg.on("dialog", _dlg))
        self.page.on("dialog", _dlg)
        # chỉ dùng 1 tab (trang báo lỗi nếu mở nhiều tab)
        for p in self.ctx.pages[1:]:
            p.close()

    def close(self):
        for f in (lambda: self.ctx.close(), lambda: self.pw.stop()):
            try:
                f()
            except Exception:
                pass

    def show(self):
        """Đưa cửa sổ Edge ra giữa màn hình để người dùng thao tác."""
        try:
            s = self.ctx.new_cdp_session(self.page)
            w = s.send("Browser.getWindowForTarget")["windowId"]
            s.send("Browser.setWindowBounds", {"windowId": w, "bounds": {"windowState": "normal"}})
            s.send("Browser.setWindowBounds", {"windowId": w, "bounds": {"left": 60, "top": 40,
                                                                         "width": 1366, "height": 900}})
        except Exception:
            pass
        self.page.bring_to_front()

    def nho_nguoi_dung(self, viec):
        self.show()
        input(f"{viec}\nLàm xong trên cửa sổ Edge vừa hiện ra rồi bấm Gửi.")

    def ocr_img(self, loc):
        return (captcha.ocr(loc.screenshot()) or "").strip().lower()  # captcha DVC là chữ thường

    # ---------------- đăng nhập ----------------
    def da_dang_nhap(self):
        self.page.goto(BASE + "tchs", wait_until="domcontentloaded", timeout=60000)
        self.page.wait_for_timeout(1500)
        return "login" not in self.page.url

    def chon_mst(self, mst):
        m = self.page.locator("#modalMST select[name='chooseMst']")
        if m.count() and m.first.is_visible():
            opts = m.first.evaluate("e=>[...e.options].map(o=>o.value)")
            v = next((o for o in opts if mst.split("-")[0] in o), opts[0] if opts else None)
            if v:
                m.first.select_option(v)
            self.page.locator("#modalMST button:has-text('Xác nhận'), #modalMST button:has-text('Đồng ý'),"
                              " #modalMST button.btn-primary").first.click()
            self.page.wait_for_timeout(2500)

    def chon_doi_tuong(self, user):
        """Hộp 'Đối tượng đăng nhập' (#modalChonDoiTuong): chọn Doanh nghiệp, hoặc Cá nhân nếu tài khoản là cá nhân."""
        p = self.page
        ten = "Cá nhân" if getattr(self, "ca_nhan", False) else "Doanh nghiệp"
        try:
            o = p.locator(f"#modalChonDoiTuong img[title='{ten}']")
            o.first.wait_for(state="visible", timeout=6000)
            o.first.click()
            p.wait_for_timeout(1500)
        except Exception:
            pass

    def dang_nhap(self, user, pwd, tries=6):
        if self.da_dang_nhap():
            print("Đã đăng nhập sẵn (phiên cũ)")
            return
        p = self.page
        for i in range(tries):
            p.goto(BASE + "login", wait_until="domcontentloaded", timeout=60000)
            p.wait_for_timeout(1200)
            try:
                p.locator("[onclick*='dangNhapLDAP']:visible").first.click()
                self.chon_doi_tuong(user)
                modal = p.locator("#modalLdap")
                modal.locator("input[name='tenDN']").wait_for(state="visible", timeout=10000)
                o_tk, o_mk = modal.locator("input[name='tenDN']"), modal.locator("input[name='matKhau']")
                o_tk.fill(user)
                o_mk.fill(pwd)
                img = modal.locator("#image-capt")
                p.wait_for_function("()=>{const i=document.querySelector('#image-capt');"
                                    "return i && i.complete && i.naturalWidth>0}", timeout=10000)
                code = self.ocr_img(img)
                modal.locator("input[name='captcha']").fill(code)
                print(f"Lần {i + 1}: captcha {code}")
                # Edge có thể tự điền mật khẩu cũ đã lưu -> kiểm tra lại ngay trước khi bấm
                if o_tk.input_value() != user or o_mk.input_value() != pwd:
                    print("   ô đăng nhập bị trình duyệt tự điền khác -> điền lại")
                    o_tk.fill(user)
                    o_mk.fill(pwd)
                btn = modal.locator("button:has-text('Đăng nhập'), button[type=submit]").last
                btn.click()
                p.wait_for_timeout(3500)
            except Exception as e:
                print(f"Lần {i + 1}: không tự điền được form đăng nhập ({str(e).splitlines()[0]})")
                break
            self.chon_mst(user)
            if "login" not in p.url:
                print("Đăng nhập dichvucong OK")
                return
            loi = p.locator(".lobibox-notify-msg, .swal2-html-container, .text-danger:visible, .alert:visible")
            msg = " | ".join(t.strip() for t in loi.all_inner_texts() if t.strip())[:200]
            print(f"   chưa vào được: {msg or p.url}")
            if msg and ("mật khẩu" in msg.lower() or "tài khoản" in msg.lower()) and "captcha" not in msg.lower():
                ghi = []
                if pwd != pwd.strip():
                    ghi.append("có khoảng trắng ở đầu/cuối")
                if re.search(r"[^\x00-\x7f]", pwd):
                    ghi.append("có chữ có dấu (bộ gõ Unikey/EVKey đang bật khi nhập?)")
                print(f"   tài khoản dùng: {user} · mật khẩu đã lưu dài {len(pwd)} ký tự"
                      + (" · " + ", ".join(ghi) if ghi else ""))
                print("   -> không thử lại để tránh cổng khóa tài khoản. Chuyển sang ĐĂNG NHẬP TAY.")
                break
        p.goto(BASE + "login", wait_until="domcontentloaded")
        self.nho_nguoi_dung(f"Không tự đăng nhập được dichvucong.gdt.gov.vn (tài khoản {user}). Hãy đăng nhập bằng tay "
                            "trên cửa sổ Edge (chọn 'Đăng nhập bằng tài khoản Thuế điện tử' -> Doanh nghiệp). "
                            "App giữ phiên đăng nhập, lần sau tự vào. Nếu đăng nhập tay được thì sửa lại mật khẩu eTax trong Quản lý tài khoản.")
        self.chon_mst(user)
        if not self.da_dang_nhap():
            raise RuntimeError("Chưa đăng nhập được dichvucong.gdt.gov.vn")

    # ---------------- tra cứu hồ sơ ----------------
    def _hien(self, loc):
        """Phần tử đang hiển thị đầu tiên (2 tab có form giống nhau, form của tab ẩn vẫn nằm trong trang)."""
        for e in loc.all():
            try:
                if e.is_visible():
                    return e
            except Exception:
                pass
        return None

    def _o_theo_nhan(self, nhan):
        """Ô nhập (đang hiển thị) nằm sau nhãn có chữ `nhan` (vd 'Từ ngày')."""
        p = self.page
        for xp in (f"//label[contains(normalize-space(.),'{nhan}')]/following::input[1]",
                   f"//*[self::label or self::span or self::div or self::td][contains(normalize-space(text()),'{nhan}')]/following::input[1]"):
            e = self._hien(p.locator("xpath=" + xp))
            if e:
                return e
        if nhan in ("Từ ngày", "Đến ngày"):  # nhãn khác -> lấy ô ngày đang hiện theo thứ tự
            ds = [e for e in p.locator("input[placeholder*='dd' i], input[placeholder*='/'], input.datepicker, "
                                       "input[class*='date' i], input[type=date]").all() if e.is_visible()]
            if len(ds) >= 2:
                return ds[0] if nhan == "Từ ngày" else ds[1]
        return p.locator(f"xpath=//label[contains(normalize-space(.),'{nhan}')]/following::input[1]").first

    def in_form(self):
        """Ghi ra log các nhãn/ô nhập đang hiện (để chẩn đoán khi trang đổi giao diện)."""
        try:
            info = self.page.evaluate("""() => [...document.querySelectorAll('label,input,button,img')]
                .filter(e => e.offsetParent !== null).slice(0, 40)
                .map(e => e.tagName + ':' + (e.innerText || e.placeholder || e.name || e.id || e.src || '').trim().slice(0, 40))""")
            print("   form đang hiện:", " | ".join(info)[:900])
        except Exception:
            pass

    def do_menu_gnt(self):
        """Dò các mục menu liên quan nộp thuế / chứng từ / giấy nộp tiền (để tìm nơi tra cứu GNT)."""
        p = self.page
        try:
            p.goto(BASE, wait_until="domcontentloaded", timeout=60000)
            p.wait_for_timeout(2500)
            ds = p.evaluate("""() => [...document.querySelectorAll('a,li,button,span')]
                .map(e => [(e.innerText || e.textContent || '').replace(/\\s+/g, ' ').trim(), e.getAttribute('href') || e.getAttribute('onclick') || ''])
                .filter(([t]) => t && t.length < 80 && /nộp thuế|nộp tiền|chứng từ|giấy nộp|nghĩa vụ|tra cứu/i.test(t))""")
            seen, out = set(), []
            for t, h in ds:
                if (t, h) not in seen:
                    seen.add((t, h))
                    out.append(f"{t} -> {h}" if h else t)
            print("   Menu liên quan nộp thuế/chứng từ:", " || ".join(out)[:2500])
        except Exception as e:
            print("   không dò được menu:", str(e)[:150])

    # ---------- Giấy nộp tiền: Dịch vụ khác > Nộp thuế > Tra cứu GNT ----------
    def mo_tra_cuu_gnt(self):
        p = self.page
        p.goto(BASE + "dich-vu-khac", wait_until="domcontentloaded", timeout=60000)
        p.wait_for_timeout(2500)
        tab = self._hien(p.get_by_text("Nộp thuế", exact=True))
        if tab:
            tab.click()
            p.wait_for_timeout(1200)
        nut = self._hien(p.get_by_text("Tra cứu GNT", exact=True)) or self._hien(p.get_by_text(re.compile("Tra cứu GNT", re.I)))
        if not nut:
            raise RuntimeError("không thấy mục 'Tra cứu GNT' (Dịch vụ khác > Nộp thuế)")
        cu = set(self.ctx.pages)
        nut.click()
        p.wait_for_timeout(4000)
        web = lambda pg: (pg.url or "").startswith("http")
        for pg in list(self.ctx.pages):  # đóng hộp hỏi quyền / trang nội bộ của Edge
            if pg not in cu and not web(pg):
                try:
                    pg.close()
                except Exception:
                    pass
        moi = [pg for pg in self.ctx.pages if pg not in cu and web(pg)]
        if moi:  # mở ở tab mới
            self.page = moi[-1]
            self.page.wait_for_load_state("domcontentloaded")
            self.page.wait_for_timeout(2500)
        elif not web(self.page):
            self.page = next((pg for pg in reversed(self.ctx.pages) if web(pg)), p)
        # Tra cứu GNT là trang thuế điện tử (etaxnnt) nằm trong khung lồng -> làm việc trong khung đó
        self.top = None
        trang = self.page
        for _ in range(60):
            khung = []
            for fr in trang.frames[1:]:
                try:
                    n = sum(1 for e in fr.locator("input:not([type=hidden]), select").all()[:40] if e.is_visible())
                    khung.append((n, fr))
                except Exception:
                    pass
            khung.sort(key=lambda t: -t[0])
            if khung and khung[0][0] >= 2:
                self.top, self.page = trang, khung[0][1]
                print("   Form Tra cứu GNT nằm trong khung:", self.page.url)
                break
            if _ in (20, 40):  # khung thuế điện tử chưa hiện form -> in nội dung + bấm lại
                for fr in trang.frames[1:]:
                    try:
                        print("   nội dung khung", fr.url[:60], ":", re.sub(r"\s+", " ", fr.inner_text("body"))[:300])
                    except Exception:
                        pass
                try:
                    b = self._hien(trang.get_by_text("Tra cứu GNT", exact=True))
                    if b:
                        print("   bấm lại 'Tra cứu GNT'")
                        b.click()
                except Exception:
                    pass
            trang.wait_for_timeout(1000)
        print("   Các trang đang mở:", [pg.url for pg in self.ctx.pages][:6], "| khung:", [f.url for f in (self.top or self.page).frames][:8])
        print("   Trang Tra cứu GNT:", self.page.url)

    def dong_khung(self):
        if getattr(self, "top", None):
            self.page, self.top = self.top, None

    HDR_GNT = r"STT.*Số tiền|Số tiền.*STT|Số giấy nộp tiền.*Trạng thái"

    def _dien_ngay(self, o, v):
        try:
            o.click(timeout=5000)
            o.fill(v)
            o.dispatch_event("change")
            o.press("Tab")
        except Exception:
            pass
        if (o.input_value() or "").strip() != v:  # ô chỉ đọc / lịch chặn gõ -> gán thẳng
            o.evaluate("(e, v) => { e.removeAttribute('readonly'); e.value = v;"
                       " e.dispatchEvent(new Event('input', {bubbles: true}));"
                       " e.dispatchEvent(new Event('change', {bubbles: true})); e.blur && e.blur(); }", v)

    def tim_gnt(self, tu, den):
        """Điền khoảng ngày rồi tra cứu. True: có bảng, False: 0 kết quả, None: không tra được.
        Form eTax có 3 cặp ngày (lập GNT / gửi GNT / nộp thuế): thử lần lượt cặp Ngày lập GNT,
        cặp Ngày nộp thuế, rồi cả 3 cặp, tới khi trang không còn báo thiếu ngày."""
        cach = getattr(self, "cach_gnt", None)
        ds_cach = [("Ngày lập GNT", (0,)), ("Ngày nộp thuế", (2,)), ("cả 3 cặp ngày", (0, 1, 2))]
        if cach:  # cách đã chạy được lần trước -> dùng luôn
            ds_cach = [c for c in ds_cach if c[0] == cach] + [c for c in ds_cach if c[0] != cach]
        for i in range(3):
            if i:
                self.dong_khung()
                self.mo_tra_cuu_gnt()
            p = self.page
            ds = [e for e in p.locator("input[placeholder*='dd' i], input[placeholder*='/'], input.datepicker, "
                                       "input[class*='date' i], input[type=date]").all() if e.is_visible()]
            if len(ds) < 2:
                self.in_form()
                print(f"   chưa thấy ô ngày (lần {i + 1}) – mở lại trang Tra cứu GNT")
                continue
            cap_ngay = [(ds[j], ds[j + 1]) for j in range(0, len(ds) - 1, 2)]
            nut = self._hien(p.get_by_role("button", name=re.compile(r"Tra cứu|Tìm kiếm", re.I))) or \
                self._hien(p.locator("input[type=submit], input[type=button][value*='Tra' i], a.btn:has-text('Tra cứu')"))
            if not nut:
                self.in_form()
                return None
            for ten, chon in ds_cach:
                for o in ds:
                    try:
                        o.evaluate("e => { e.value = ''; }")
                    except Exception:
                        pass
                for j in chon:
                    if j < len(cap_ngay):
                        self._dien_ngay(cap_ngay[j][0], tu)
                        self._dien_ngay(cap_ngay[j][1], den)
                try:
                    p.locator("body").click(position={"x": 5, "y": 5}, timeout=3000)  # đóng lịch chọn ngày
                except Exception:
                    pass
                try:
                    gt = [o.input_value() for o in ds]
                except Exception:
                    gt = []
                print(f"   điền {ten}: {gt}")
                self.hop_thoai.clear()
                try:
                    nut.click(timeout=8000)
                except Exception as e:
                    print("   không bấm được Tra cứu:", str(e).splitlines()[0][:120])
                    break
                p.wait_for_timeout(4500)
                bao = " | ".join(self.hop_thoai)
                if bao:
                    print("   trang báo:", bao[:200])
                    if re.search(r"không được quá|vượt quá|quá \d+ ngày|tối đa", bao, re.I):
                        raise QuaDai(bao[:150])
                    if re.search(r"bắt buộc|phải nhập|chưa nhập|không hợp lệ|sai định dạng", bao, re.I):
                        continue  # thử cách điền ngày khác
                txt = p.inner_text("body")
                m = re.search(r"Có\s*(\d+)\s*bản ghi", txt, re.I)
                if m:
                    print(f"   Trang báo: có {m[1]} bản ghi")
                if self.doc_bang(self.HDR_GNT):
                    self.cach_gnt = ten
                    return True
                if (m and m[1] == "0") or re.search(r"không có dữ liệu|không tìm thấy|không có bản ghi", txt, re.I):
                    self.cach_gnt = ten
                    return False
            print(f"   tra GNT lần {i + 1} chưa được")
        self.in_form()
        return None

    def toi_trang(self, trang):
        for k in range(2, trang + 1):
            if not self.trang_sau(k):
                return False
        return True

    def tim_kiem(self, tu, den, tab_etax=False):
        """Tra cứu 1 khoảng ngày. Trang giới hạn khoảng ngày -> raise QuaDai để chia nhỏ."""
        p = self.page
        p.goto(BASE + "tchs", wait_until="domcontentloaded", timeout=60000)
        p.wait_for_timeout(1500)
        if tab_etax:
            nut = self._hien(p.get_by_text("Tra cứu hồ sơ đã nộp trên thuế điện tử")) or \
                p.get_by_text(re.compile("đã nộp trên thuế điện tử", re.I)).first
            nut.click(timeout=15000)
            p.wait_for_timeout(2500)
        tb = []
        for i in range(5):
            for nhan, v in (("Từ ngày", tu), ("Đến ngày", den)):
                o = self._o_theo_nhan(nhan)
                o.click()
                o.fill("")
                o.type(v, delay=20)
                o.press("Escape")
            o = self._o_theo_nhan("Mã xác nhận")
            img = self._hien(p.locator("xpath=//label[contains(normalize-space(.),'Mã xác nhận')]/following::img[1]")) or \
                self._hien(p.locator("img[src*='captcha' i], img[id*='capt' i], img[src^='data:image']")) or \
                p.locator("xpath=//label[contains(normalize-space(.),'Mã xác nhận')]/following::img[1]").first
            code = self.ocr_img(img).lower()
            o.fill(code)
            (self._hien(p.get_by_role("button", name=re.compile("Tìm kiếm"))) or
             p.get_by_role("button", name=re.compile("Tìm kiếm")).first).click()
            p.wait_for_timeout(3500)
            txt = p.inner_text("body")
            m = re.search(r"Tổng số bản ghi:?\s*(\d+)", txt)
            if m:
                print(f"   Trang báo: tổng số bản ghi {m[1]}")
            if re.search(r"Tổng số bản ghi:?\s*0\b|không có dữ liệu|Không tìm thấy", txt, re.I):
                return False
            rows = self.doc_bang()
            if any(len([x for x in r.get("_raw", []) if x]) >= 3 for r in rows):
                return True
            tb = []
            for sel in (".lobibox-notify-msg", ".swal2-html-container", ".alert:visible", ".text-danger:visible",
                        ".error:visible", ".invalid-feedback:visible", ".toast-message"):
                try:
                    tb += [t.strip() for t in p.locator(sel).all_inner_texts() if t.strip()]
                except Exception:
                    pass
            if re.search(r"không được quá|vượt quá|quá \d+ ngày", " ".join(tb), re.I):
                raise QuaDai(" | ".join(tb)[:150])
            print(f"   tìm kiếm lần {i + 1} chưa có kết quả (captcha {code}){' – trang báo: ' + ' | '.join(tb)[:200] if tb else ''}")
        if re.search(r"chọn từ ngày|nhập.*ngày", " ".join(tb), re.I):
            return None  # trang không nhận khoảng ngày -> bỏ đoạn này (bảng đang hiện là kết quả cũ, không đọc)
        self.nho_nguoi_dung("Không tự tra cứu được. Hãy nhập ngày + mã xác nhận và bấm Tìm kiếm trên Edge.")
        return True if self.doc_bang() else None  # None = không tra được (khác 0 hồ sơ)

    def doc_bang(self, hdr=None):
        """Đọc bảng kết quả hiện tại: list dict theo tiêu đề cột. hdr: regex bắt buộc có trong dòng tiêu đề."""
        return self.page.evaluate("""(hdr) => {
            const txt = e => (e.innerText || e.textContent || '').replace(/\\s+/g, ' ').trim();
            let ts = [...document.querySelectorAll('table')].filter(x => x.offsetParent !== null && x.querySelector('tr td'));
            if (hdr) ts = ts.filter(x => { const rs = [...x.querySelectorAll('tr')], h = rs.find(r => r.querySelector('th')) || rs[0];
                                           return h && new RegExp(hdr, 'i').test(txt(h)); });
            if (hdr) ts = ts.filter(x => !ts.some(y => y !== x && x.contains(y)));  // bảng trong cùng
            if (!ts.length) return [];
            const t = ts.find(x => /mã hồ sơ|tờ khai|tên tthc|số chứng từ|số gnt|giấy nộp|số tham chiếu|mã tham chiếu/i.test(txt(x))) || ts.sort((a, b) => b.rows.length - a.rows.length)[0];
            const trs = [...t.querySelectorAll('tr')];
            let hs = [], start = 0;
            const hrows = trs.filter(r => r.querySelector('th'));
            if (hrows.length) { hs = [...hrows[hrows.length - 1].children].map(txt); start = trs.indexOf(hrows[hrows.length - 1]) + 1; }
            else { hs = [...trs[0].children].map(txt); start = 1; }
            return trs.slice(start).filter(tr => tr.querySelectorAll('td').length > 2).map((tr, i) => {
                tr.setAttribute('data-hdrow', i);
                const o = {_row: i, _raw: [...tr.children].map(txt)};
                [...tr.children].forEach((td, j) => { o[hs[j] || ('c' + j)] = txt(td); });
                o._links = [...tr.querySelectorAll('a,button,i[onclick],span[onclick]')].length;
                return o;
            });
        }""", hdr)

    def trang_sau(self, so):
        try:
            m = re.search(r"Trang\s*(\d+)\s*/\s*(\d+)", self.page.inner_text("body"))
        except Exception:
            m = None
        if m and so > int(m[2]):
            return False
        nut = self.page.locator(f"xpath=//*[self::a or self::button or self::li][normalize-space(.)='{so}']"
                                f"[not(ancestor::*[contains(@class,'datepicker') or contains(@class,'calendar')])]")
        nut_hien = self._hien(nut)
        if not nut_hien and m:  # ô "Đến trang" + nút Go
            o = self._hien(self.page.locator("xpath=//*[contains(normalize-space(text()),'Đến trang')]/following::input[1]"))
            if o:
                o.fill(str(so))
                go = self._hien(self.page.locator("xpath=//*[contains(normalize-space(text()),'Đến trang')]/following::*[self::img or self::input[@type='button' or @type='image' or @type='submit'] or self::a or self::button][1]"))
                (go.click() if go else o.press("Enter"))
                self.page.wait_for_timeout(3000)
                return True
        if not nut_hien:
            return False
        try:
            nut_hien.click(timeout=8000)
        except Exception:
            return False
        self.page.wait_for_timeout(2500)
        return True

    def tai_file_dong(self, idx, out_dir, prefix):
        """Bấm vào nút xem/tải trên dòng idx, bắt mọi file tải về (kể cả trong cửa sổ chi tiết)."""
        p = self.page
        top = getattr(self, "top", None) or p  # đang làm trong khung lồng -> tải/bàn phím qua trang chứa
        saved = []
        row = p.locator(f"tr[data-hdrow='{idx}']").first
        if not row.count():
            self.doc_bang()
            row = p.locator(f"tr[data-hdrow='{idx}']").first
        for el in row.locator("a, button, i[onclick], span[onclick]").all()[:4]:
            try:
                with top.expect_download(timeout=6000) as d:
                    el.click()
                f = d.value
                fp = os.path.join(out_dir, f"{prefix}_{f.suggested_filename}")
                f.save_as(fp)
                saved.append(fp)
                continue
            except Exception:
                pass
            # mở chi tiết (modal/trang) -> tìm link tải trong đó
            p.wait_for_timeout(1500)
            cands = p.locator("a:visible, button:visible").filter(
                has_text=re.compile(r"tải|download|\.xml|\.pdf|tệp|file", re.I))
            for c in cands.all()[:10]:
                try:
                    with top.expect_download(timeout=6000) as d:
                        c.click()
                    f = d.value
                    fp = os.path.join(out_dir, f"{prefix}_{f.suggested_filename}")
                    if not os.path.exists(fp):
                        f.save_as(fp)
                        saved.append(fp)
                except Exception:
                    pass
            # đóng chi tiết
            try:
                top.keyboard.press("Escape")
                if top is p and "tchs" not in p.url:
                    p.go_back()
                p.wait_for_timeout(800)
            except Exception:
                pass
        return saved


def tai_gnt(d, doan, out, loi_doan):
    """Tải danh sách + file giấy nộp tiền: Dịch vụ khác > Nộp thuế > Tra cứu GNT."""
    os.makedirs(out, exist_ok=True)
    print("\n>>> Giấy nộp tiền: Dịch vụ khác > Nộp thuế > Tra cứu GNT")
    try:
        d.mo_tra_cuu_gnt()
    except Exception as e:
        print("   lỗi mở Tra cứu GNT:", str(e).splitlines()[0][:200])
        d.in_form()
        loi_doan.append("GNT: không mở được trang Tra cứu GNT")
        return
    d.in_form()
    from datetime import datetime, timedelta
    # trang GNT cho tra khoảng dài -> gộp theo năm (nếu trang báo quá dài sẽ tự chia nhỏ)
    t1 = datetime.strptime(doan[0][0], "%d/%m/%Y")
    t2 = datetime.strptime(doan[-1][1], "%d/%m/%Y")
    nam = []
    while t1 <= t2:
        cuoi = datetime(t1.year + (t1.month == 12), t1.month % 12 + 1, 1) - timedelta(days=1)
        e = min(t2, cuoi)  # tra từng tháng một
        nam.append((t1.strftime("%d/%m/%Y"), e.strftime("%d/%m/%Y")))
        t1 = e + timedelta(days=1)
    viec, tat_ca, vi, cot = nam, [], -1, False
    while vi + 1 < len(viec):
        vi += 1
        tu, den = viec[vi]
        kiem_tra()
        tien_do(0.5 + 0.5 * vi / len(viec), f"Tra cứu giấy nộp tiền {tu}-{den}")
        print(f"\n>>> Tra cứu GNT: {tu} - {den}")
        try:
            co = d.tim_gnt(tu, den)
        except QuaDai as e:
            a1, a2 = (datetime.strptime(x, "%d/%m/%Y") for x in (tu, den))
            if a1 >= a2:
                continue
            g = a1 + (a2 - a1) / 2
            g = datetime(g.year, g.month, g.day)
            viec[vi + 1:vi + 1] = [(tu, g.strftime("%d/%m/%Y")), ((g + timedelta(days=1)).strftime("%d/%m/%Y"), den)]
            print(f"   trang báo: {e} -> chia nhỏ khoảng ngày")
            continue
        except Exception as e:
            print("   lỗi tra GNT:", str(e).splitlines()[0][:200])
            co = None
        if co is None:
            loi_doan.append(f"GNT {tu}-{den}")
            print("   ⚠ không tra được đoạn này")
            hong = locals().get("hong", 0) + 1
            if hong >= 2 and not tat_ca:  # trang không có form tra cứu -> dừng, khỏi thử hết các đoạn
                print("   ⚠ Không thấy form Tra cứu GNT – dừng phần GNT. Gửi nhật ký này cho hỗ trợ.")
                break
            continue
        hong = 0
        if not co:
            print("   0 giấy nộp tiền")
            continue
        trang = 1
        while True:
            rows = d.doc_bang(d.HDR_GNT)
            if rows and not cot:
                print("   Cột:", [k for k in rows[0] if not k.startswith("_")])
                cot = True
            k_gnt = next((k for k in (rows[0] if rows else {}) if re.search(r"số giấy nộp tiền|số gnt", k, re.I)), None)
            if k_gnt:  # bỏ dòng chi tiết (HSKT) không có số giấy nộp tiền
                rows = [r for r in rows if r.get(k_gnt)]
            for r in rows:
                kiem_tra()
                print("   -", " | ".join(x for x in r.get("_raw", []) if x)[:160])
                so = (r.get(k_gnt) if k_gnt else "") or next((v for k, v in r.items() if not k.startswith("_") and re.search(r"số (gnt|chứng từ|tham chiếu)|mã (tham chiếu|giao dịch)", k, re.I) and v), "")
                r["_files"] = []
                if r.get("_links"):
                    r["_files"] = d.tai_file_dong(r["_row"], out, re.sub(r"[^\w.-]", "_", so or f"gnt_{tu.replace('/', '')}_{r['_row']}"))
                    print(f"     file: {[os.path.basename(x) for x in r['_files']] or 'không có'}")
                    if not globals().get("_DA_IN_THE"):
                        for x in r["_files"]:  # ghi tên các thẻ XML của 1 GNT (để đối chiếu cột)
                            try:
                                import zipfile
                                b = zipfile.ZipFile(x).read(zipfile.ZipFile(x).namelist()[0]) if x.lower().endswith(".zip") else open(x, "rb").read()
                                the = sorted(set(re.findall(rb"<([A-Za-z_][\w.-]*)[ >]", b[:200000])))
                                print("     thẻ XML GNT:", b" ".join(the)[:700].decode("utf-8", "ignore"))
                                globals()["_DA_IN_THE"] = True
                                break
                            except Exception:
                                pass
                    if not d.page.locator("tr[data-hdrow]").count() and len(d.doc_bang(d.HDR_GNT)) < len(rows):
                        try:
                            ok = d.tim_gnt(tu, den) and d.toi_trang(trang) and d.doc_bang(d.HDR_GNT)
                        except QuaDai:
                            ok = False
                        if not ok:
                            print("   không mở lại được trang kết quả – bỏ qua tải file các GNT còn lại")
                            break
            tat_ca += rows
            trang += 1
            if trang > 100 or not d.trang_sau(trang):
                break
    jp = os.path.join(out, "ds_gnt.json")
    cu = json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else []
    key = lambda r: " | ".join(x for x in r.get("_raw", []) if x)
    gop = {key(r): r for r in cu}
    gop.update({key(r): r for r in tat_ca})
    json.dump(list(gop.values()), open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\nTổng {len(tat_ca)} giấy nộp tiền, tải {sum(len(r['_files']) for r in tat_ca)} file -> {out}")


def run(a, pwd):
    out = os.path.join(a.out, "tokhai")
    os.makedirs(out, exist_ok=True)
    prof = getattr(a, "profile", None) or os.path.join(DATA, "profiles_dvc", a.user)
    os.makedirs(prof, exist_ok=True)
    d = Dvc(prof, an=getattr(a, "an", True))
    try:
        d.dang_nhap(a.user, pwd)
        tat_ca = []
        from datetime import datetime, timedelta
        t1, t2 = (datetime.strptime(x, "%d/%m/%Y") for x in (a.tu, a.den))
        hom_nay = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        if t2 > hom_nay:  # trang không cho chọn ngày tương lai ("Vui lòng chọn từ ngày - đến ngày!")
            t2 = hom_nay
        doan = []  # trang chỉ cho tra tối đa 30 ngày -> chia thành các đoạn 30 ngày liên tiếp
        while t1 <= t2:
            e = min(t2, t1 + timedelta(days=29))
            doan.append((t1.strftime("%d/%m/%Y"), e.strftime("%d/%m/%Y")))
            t1 = e + timedelta(days=1)
        viec = [(t, x) for t in (False, True) for x in doan] if getattr(a, "tokhai", True) else []
        loi_doan = []
        vi = -1
        while vi + 1 < len(viec):
            vi += 1
            tab_etax, (tu, den) = viec[vi]
            kiem_tra()
            tien_do(vi / len(viec), f"Tra cứu tờ khai {'thuế điện tử' if tab_etax else 'DVC'} {tu}-{den}")
            ten = "thuế điện tử" if tab_etax else "DVC"
            print(f"\n>>> Tra cứu hồ sơ đã nộp trên {ten}: {tu} - {den}")
            try:
                co = d.tim_kiem(tu, den, tab_etax)
            except QuaDai as e:  # chia đôi khoảng ngày rồi tra lại
                a1, a2 = (datetime.strptime(x, "%d/%m/%Y") for x in (tu, den))
                if a1 >= a2:
                    print(f"   trang báo: {e}")
                    continue
                g = a1 + (a2 - a1) / 2
                g = datetime(g.year, g.month, g.day)
                viec[vi + 1:vi + 1] = [(tab_etax, (tu, g.strftime("%d/%m/%Y"))),
                                       (tab_etax, ((g + timedelta(days=1)).strftime("%d/%m/%Y"), den))]
                print(f"   trang báo: {e} -> chia nhỏ khoảng ngày")
                continue
            except Exception as e:
                print(f"   lỗi tra cứu {ten}: {str(e).splitlines()[0]}")
                d.in_form()
                loi_doan.append(f"{ten} {tu}-{den}")
                continue
            if co is None:
                print("   ⚠ không tra được đoạn này (captcha/trang lỗi)")
                loi_doan.append(f"{ten} {tu}-{den}")
                continue
            if not co:
                print("   0 hồ sơ")
                continue
            trang, tai_file = 1, not getattr(a, "khong_file", False)
            while True:
                rows = d.doc_bang()
                if rows and trang == 1:
                    print("   Cột:", [k for k in rows[0] if not k.startswith("_")])
                for r in rows:
                    kiem_tra()
                    print("   -", " | ".join(x for x in r.get("_raw", []) if x)[:160])
                    r["_nguon"] = ten
                    r["_files"] = []
                    if tai_file:
                        ma = r.get("Mã hồ sơ") or f"{ten}_{trang}_{r['_row']}"
                        r["_files"] = d.tai_file_dong(r["_row"], out, re.sub(r"[^\w.-]", "_", ma))
                        print(f"     file: {[os.path.basename(x) for x in r['_files']] or 'không có'}")
                        if not d.page.locator("tr[data-hdrow]").count() and len(d.doc_bang()) < len(rows):
                            print("   (trang kết quả bị đóng khi mở chi tiết – tra cứu lại để tải tiếp)")
                            try:
                                ok = d.tim_kiem(tu, den, tab_etax) and d.toi_trang(trang) and d.doc_bang()
                            except QuaDai:
                                ok = False
                            if not ok:
                                print("   không mở lại được trang kết quả – bỏ qua tải file các hồ sơ còn lại")
                                tai_file = False
                tat_ca += rows
                print(f"   trang {trang}: {len(rows)} hồ sơ")
                trang += 1
                if trang > 200 or not d.trang_sau(trang):
                    break
        jp = os.path.join(out, "ds_ho_so.json")
        cu = json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else []
        key = lambda r: (r.get("_nguon"), r.get("Mã hồ sơ") or json.dumps(r, ensure_ascii=False, sort_keys=True))
        gop = {key(r): r for r in cu}
        gop.update({key(r): r for r in tat_ca})
        json.dump(list(gop.values()), open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        n_file = sum(len(r["_files"]) for r in tat_ca)
        if viec:
            print(f"\nTổng {len(tat_ca)} hồ sơ, tải {n_file} file -> {out}")
        if getattr(a, "gnt", False):
            try:
                tai_gnt(d, doan, os.path.join(os.path.dirname(out), "gnt"), loi_doan)
            except DungTai:
                raise
            except Exception as e:
                print("❌ LỖI giấy nộp tiền:", str(e).splitlines()[0][:300])
                loi_doan.append("GNT: " + str(e).splitlines()[0][:120])
        if loi_doan:
            print(f"⚠ Chưa tra được {len(loi_doan)} đoạn: {', '.join(loi_doan)} – chạy lại để tải đủ")
        return {"ho_so": len(tat_ca), "file": n_file, "loi_doan": loi_doan}
    finally:
        d.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-u", "--user", required=True, help="Tài khoản Thuế điện tử (vd MST-QL)")
    ap.add_argument("-p", "--password")
    ap.add_argument("--tu", required=True)
    ap.add_argument("--den", required=True)
    ap.add_argument("--out", default="to_khai")
    ap.add_argument("--hien", action="store_true", help="hiện cửa sổ Edge")
    a = ap.parse_args()
    a.an = not a.hien
    run(a, a.password or getpass.getpass("Mật khẩu: "))


if __name__ == "__main__":
    main()
