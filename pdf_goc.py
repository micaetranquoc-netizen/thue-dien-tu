"""Lấy PDF hóa đơn GỐC từ trang tra cứu của nhà cung cấp HĐĐT (MISA, EasyInvoice, Viettel, VNPT, BKAV, FAST,
HiLo, ngân hàng tự phát hành…).

Mỗi nhà cung cấp một kiểu trang, nên dùng cách chung:
  1. Link tải thẳng đã biết (vd MISA DownloadHandler) -> tải luôn.
  2. Mở trang tra cứu bằng Edge, tự tìm ô nhập "mã tra cứu" (và MST người bán nếu trang hỏi), đọc captcha ảnh
     bằng OCR, bấm Tra cứu, rồi bắt file PDF (tải về / tab mới / khung xem / nút "Tải PDF").
  3. Cách làm được ở mỗi trang (ô nào, nút nào) được ghi nhớ vào ncc_hoc.json để lần sau làm nhanh.
Không lấy được thì trả None -> nơi gọi dựng PDF từ XML.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36 Edg/120"

# trang tra cứu theo MST tổ chức cung cấp giải pháp (MSTTCGP) khi XML không ghi link
TRANG_NCC = {
    "0101243150": "https://www.meinvoice.vn/tra-cuu",
    "0100109106": "https://vinvoice.viettel.vn/utilities/invoice-search",
    "0101360697": "https://van.ehoadon.vn/TCHD",
    "0106713804": "https://tracuuhddt78.hilo.com.vn",
    "0100727825": "https://einvoice.fast.com.vn",
    "0105987432": "http://{mst}hd.easyinvoice.vn",  # EasyInvoice: mỗi người bán 1 trang riêng
    "0106858609": "https://tracuuhoadon.vetc.com.vn",
}

O_MA = [  # ô nhập mã tra cứu
    "input[name*='matracuu' i]", "input[id*='matracuu' i]", "input[name*='ma_tra_cuu' i]", "input[id*='ma_tra_cuu' i]",
    "input[name*='lookup' i]", "input[id*='lookup' i]", "input[name*='searchcode' i]", "input[id*='searchcode' i]",
    "input[name*='invoicecode' i]", "input[id*='invoicecode' i]", "input[name*='transaction' i]",
    "input[name*='fkey' i]", "input[id*='fkey' i]", "input[name*='secret' i]", "input[name*='code' i]:not([name*='captcha' i])",
    "input[placeholder*='tra cứu' i]", "input[placeholder*='mã hóa đơn' i]", "input[placeholder*='mã nhận' i]",
    "input[placeholder*='invoice code' i]", "input[placeholder*='search code' i]", "input[placeholder*='mã bảo mật' i]",
    "input[placeholder*='bí mật' i]", "input[placeholder*='secret' i]", "input[formcontrolname*='secret' i]",
    "input[formcontrolname*='lookup' i]", "input[formcontrolname*='code' i]:not([formcontrolname*='captcha' i])",
    "input[name*='reservation' i]", "input[id*='secret' i]",
]
O_MST = ["input[name*='mst' i]:not([name*='captcha' i])", "input[id*='mst' i]", "input[name*='taxcode' i]",
         "input[formcontrolname*='tax' i]", "input[formcontrolname*='mst' i]", "input[name*='supplier' i]",
         "input[id*='taxcode' i]", "input[placeholder*='mã số thuế' i]", "input[placeholder*='tax code' i]"]
O_CAP = ["input[name*='captcha' i]", "input[id*='captcha' i]", "input[formcontrolname*='captcha' i]", "input[name*='capcha' i]", "input[id*='capcha' i]",
         "input[placeholder*='xác nhận' i]", "input[placeholder*='xác thực' i]", "input[placeholder*='captcha' i]",
         "input[placeholder*='mã kiểm tra' i]", "input[name*='verify' i]"]
ANH_CAP = ["img[src*='captcha' i]", "img[id*='captcha' i]", "img[class*='captcha' i]", "img[src*='capcha' i]",
           "img[src*='Captcha' i]", "canvas[id*='captcha' i]", "img[src^='data:image'][width]"]
NUT_TIM = re.compile(r"^\s*(tra cứu|tìm kiếm|tìm|xem hóa đơn|search|lookup|tra cuu)\s*$", re.I)
NUT_PDF = re.compile(r"tải.*pdf|pdf|tải hóa đơn|tải file|tải về|download|xem hóa đơn|bản thể hiện", re.I)


class LayPdfGoc:
    def __init__(self, data_dir, hien=False, hoi_captcha=None, log=print):
        self.data_dir, self.hien, self.hoi, self.log = data_dir, hien, hoi_captcha, log
        self.hoc_file = os.path.join(data_dir, "ncc_hoc.json")
        try:
            self.hoc = json.load(open(self.hoc_file, encoding="utf-8"))
        except Exception:
            self.hoc = {}
        self.pw = self.ctx = None
        self.hong = {}  # host -> số lần thất bại liên tiếp

    # ---------------- tiện ích ----------------
    def _luu_hoc(self):
        try:
            json.dump(self.hoc, open(self.hoc_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception:
            pass

    @staticmethod
    def host(u):
        return urllib.parse.urlparse(u).netloc.lower()

    def _mo(self):
        if self.ctx:
            return
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        args = ["--no-first-run", "--no-default-browser-check", "--disable-blink-features=AutomationControlled"]
        if not self.hien:
            args.append("--window-position=-32000,-32000")
        last = None
        for ch in ("msedge", "chrome", None):
            try:
                self.ctx = self.pw.chromium.launch_persistent_context(
                    os.path.join(self.data_dir, "profiles_ncc"), headless=False, args=args, accept_downloads=True,
                    viewport={"width": 1280, "height": 900}, locale="vi-VN", **({"channel": ch} if ch else {}))
                break
            except Exception as e:
                last = e
        if not self.ctx:
            raise RuntimeError(f"Không mở được Edge: {last}")

    def dong(self):
        try:
            if self.ctx:
                self.ctx.close()
            if self.pw:
                self.pw.stop()
        except Exception:
            pass
        self.ctx = self.pw = None

    # ---------------- 1. link tải thẳng ----------------
    def tai_thang(self, r):
        ma, link, ncc = (r.get("ma_tc") or "").strip(), (r.get("link_tc") or "").strip(), (r.get("ncc") or "")
        urls = []
        if ma and ("MISA" in ncc or "meinvoice" in link):
            urls.append("https://www.meinvoice.vn/tra-cuu/DownloadHandler.ashx?Type=pdf&Code=" + urllib.parse.quote(ma))
        if link and re.search(r"\.pdf(\?|$)|download|getpdf|type=pdf|exportpdf", link, re.I):
            urls.append(link)
        for u in urls:
            try:
                data = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=25).read(30_000_000)
                if data[:4] == b"%PDF":
                    return data
            except Exception:
                pass
        return None

    # ---------------- 2. tự thao tác trang tra cứu ----------------
    def _hien(self, p, sels):
        for s in sels:
            try:
                for e in p.locator(s).all()[:5]:
                    if e.is_visible() and e.is_enabled():
                        return e, s
            except Exception:
                pass
        return None, None

    def _dien(self, o, v):
        try:
            o.click(timeout=3000)
            o.fill("")
            o.type(v, delay=15)
        except Exception:
            o.evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles:true}));"
                       " e.dispatchEvent(new Event('change', {bubbles:true})); }", v)

    def _bat_pdf(self, p, bat, giay=12):
        """Chờ PDF xuất hiện: tải về, phản hồi application/pdf (tab mới / khung / ajax)."""
        het = time.time() + giay
        while time.time() < het:
            if bat:
                return bat[0]
            p.wait_for_timeout(500)
        return None

    def lay(self, r):
        """Trả bytes PDF gốc hoặc None."""
        data = self.tai_thang(r)
        if data:
            return data, "link trực tiếp"
        ma, link = (r.get("ma_tc") or "").strip(), (r.get("link_tc") or "").strip()
        if not link:
            mau = TRANG_NCC.get(r.get("tcgp") or "")
            link = mau.format(mst=r.get("mst_ban") or "") if mau else ""
        if not link:
            return None, "không có trang tra cứu"
        if not ma and not r.get("link_rieng"):
            return None, "không có mã tra cứu"
        h = self.host(link)
        if self.hong.get(h, 0) >= 3:
            return None, f"bỏ qua {h} (3 lần liền không lấy được)"
        try:
            self._mo()
            data, cach = self._thu_trang(link, ma, r)
        except Exception as e:
            data, cach = None, f"lỗi {type(e).__name__}: {str(e).splitlines()[0][:120]}"
        self.hong[h] = 0 if data else self.hong.get(h, 0) + 1
        return data, cach

    def _thu_trang(self, link, ma, r):
        h = self.host(link)
        hoc = self.hoc.get(h, {})
        bat = []

        def nghe(resp):
            try:
                ct = (resp.headers or {}).get("content-type", "")
                cd = (resp.headers or {}).get("content-disposition", "")
                if "pdf" in ct.lower() or ".pdf" in cd.lower():
                    b = resp.body()
                    if b[:4] == b"%PDF":
                        bat.append(b)
            except Exception:
                pass

        def tai_ve(dl):
            try:
                path = dl.path()
                b = open(path, "rb").read()
                if b[:4] == b"%PDF":
                    bat.append(b)
            except Exception:
                pass

        self.ctx.on("response", nghe)
        p = self.ctx.new_page()
        p.on("download", tai_ve)
        self.ctx.on("page", lambda pg: pg.on("download", tai_ve))
        try:
            p.goto(link, wait_until="domcontentloaded", timeout=45000)
            p.wait_for_timeout(2500)
            if bat:  # link riêng mở ra luôn PDF
                return bat[0], "mở link"
            if not ma:
                b = self._bam_pdf(p, bat, hoc)
                return (b, "nút tải trên trang") if b else (None, "link riêng nhưng không thấy PDF")
            for lan in range(3):
                o_ma, s_ma = self._hien(p, ([hoc["ma"]] if hoc.get("ma") else []) + O_MA)
                if not o_ma:  # đoán: ô chữ đầu tiên đang hiện
                    o_ma, s_ma = self._hien(p, ["input[type=text]", "input:not([type])"])
                if not o_ma:
                    return None, "không thấy ô nhập mã tra cứu"
                self._dien(o_ma, ma)
                o_mst, _ = self._hien(p, O_MST)
                if o_mst and o_mst != o_ma and r.get("mst_ban"):
                    self._dien(o_mst, r["mst_ban"])
                o_cap, _ = self._hien(p, O_CAP)
                if o_cap:
                    anh, _ = self._hien(p, ANH_CAP)
                    code = ""
                    if anh:
                        png = anh.screenshot()
                        import captcha
                        code = (captcha.ocr(png) or "")
                        if (not code or lan == 2) and self.hoi:
                            import base64
                            code = self.hoi(base64.b64encode(png).decode()) or code
                    if not code:
                        return None, "trang có captcha nhưng không đọc được"
                    self._dien(o_cap, code)
                nut = None
                if hoc.get("nut"):
                    nut, _ = self._hien(p, [hoc["nut"]])
                if not nut:
                    for cand in p.locator("button, input[type=submit], input[type=button], a").all()[:80]:
                        try:
                            t = (cand.inner_text() if cand.evaluate("e=>e.tagName") != "INPUT" else cand.get_attribute("value")) or ""
                            if NUT_TIM.search(t) and cand.is_visible():
                                nut = cand
                                break
                        except Exception:
                            pass
                if nut:
                    nut.click(timeout=8000)
                else:
                    o_ma.press("Enter")
                b = self._bat_pdf(p, bat, 8)
                if not b:
                    b = self._bam_pdf(p, bat, hoc)
                if b:
                    self.hoc[h] = {"ma": s_ma, **({"nut": hoc.get("nut")} if hoc.get("nut") else {})}
                    self._luu_hoc()
                    return b, "tra cứu trên trang NCC"
                txt = p.inner_text("body")[:3000].lower()
                if not o_cap or not re.search(r"captcha|mã xác nhận|mã kiểm tra|xác thực.*không đúng|sai mã", txt):
                    break  # không phải do captcha -> thôi
            return None, "đã tra nhưng không thấy file PDF"
        finally:
            try:
                self.ctx.remove_listener("response", nghe)
            except Exception:
                pass
            for pg in self.ctx.pages[1:] if len(self.ctx.pages) > 1 else []:
                try:
                    pg.close()
                except Exception:
                    pass
            try:
                p.close()
            except Exception:
                pass

    def _bam_pdf(self, p, bat, hoc):
        """Trên trang kết quả: bấm nút/link tải PDF; cũng kiểm tra iframe/embed đang xem PDF."""
        if bat:
            return bat[0]
        for f in p.frames:
            try:
                for e in f.locator("iframe[src], embed[src], object[data]").all()[:5]:
                    src = e.get_attribute("src") or e.get_attribute("data") or ""
                    if src and not src.startswith("about:"):
                        resp = p.request.get(urllib.parse.urljoin(f.url, src), timeout=30000)
                        b = resp.body()
                        if b[:4] == b"%PDF":
                            return b
            except Exception:
                pass
        ung = []
        for f in p.frames:
            try:
                for e in f.locator("a, button, input[type=button], [onclick]").all()[:150]:
                    try:
                        t = ((e.inner_text() or "") + " " + (e.get_attribute("title") or "") + " " +
                             (e.get_attribute("value") or "") + " " + (e.get_attribute("href") or "")).strip()
                    except Exception:
                        continue
                    if NUT_PDF.search(t) and not re.search(r"xml|zip|excel", t, re.I) and e.is_visible():
                        ung.append((0 if re.search(r"pdf", t, re.I) else 1, e))
            except Exception:
                pass
        ung.sort(key=lambda x: x[0])
        for _, e in ung[:4]:
            try:
                e.click(timeout=6000)
            except Exception:
                continue
            b = self._bat_pdf(p, bat, 10)
            if b:
                return b
        return None
