"""Mở trang hóa đơn điện tử của nhà cung cấp (Yamaha, Viettel…) để lấy PDF/XML gốc trực tiếp.

App điền sẵn tài khoản đã gán (có captcha thì người dùng gõ captcha rồi bấm đăng nhập). Mọi file PDF/XML/ZIP tải hoặc xem trong cửa sổ đó được app giữ lại.
Bấm tải mẫu 1 dòng -> app nhớ chuỗi thao tác (nút trong dòng + các nút bấm sau đó) và lặp lại cho mọi dòng, mọi trang.
Không phụ thuộc cấu trúc riêng của từng trang, nên không cần viết riêng cho mỗi nhà cung cấp.
"""
import base64
import hashlib
import json
import os
import re
import time
import urllib.parse

from dieu_khien import DungTai, kiem_tra, tien_do

TOI_DA = 40_000_000

JS = r"""(() => {
  if (window.__hdmax) return; window.__hdmax = 1;
  const HANG = 'tr, [role=row], li, .ant-table-row, .el-table__row, mat-row';
  const gui = o => { try { window.hdmaxGui(o) } catch (e) {} };
  // ghi lại thao tác bấm của người dùng để học cách tải 1 dòng
  const duong = (goc, e) => { const p = []; while (e && e !== goc) { p.unshift([...e.parentElement.children].indexOf(e)); e = e.parentElement } return p };
  const css = e => { const p = []; let n = e;
    while (n && n.nodeType === 1 && n !== document.body && p.length < 8) {
      if (n.id && !/\d{3,}/.test(n.id)) { p.unshift('#' + CSS.escape(n.id)); break }
      const ae = n.parentElement ? [...n.parentElement.children].filter(x => x.tagName === n.tagName) : [n];
      p.unshift(n.tagName.toLowerCase() + (ae.length > 1 ? `:nth-of-type(${ae.indexOf(n) + 1})` : '')); n = n.parentElement }
    return p.join(' > ') };
  const nut = e => e.closest('a,button,input,[role=button],[onclick]') || e;
  document.addEventListener('click', ev => {
    if (!ev.isTrusted || window.__hdTu) return;
    const e0 = ev.composedPath()[0]; if (!(e0 instanceof Element) || e0.getRootNode() !== document) return;
    const e = nut(e0), h = e.closest(HANG), bang = h && h.parentElement;
    const laHang = h && !e.closest('thead,nav,.pagination,[class*=paginat],[class*=menu]') && bang.children.length >= 1 &&
      (h.tagName !== 'LI' || h.innerText.length > 30);
    gui({ k: 'bam', hang: !!laHang, duong: laHang ? duong(h, e) : null, css: css(e), the: e.tagName, chu: (e.innerText || e.value || e.title || '').trim().slice(0, 40),
          the_hang: laHang ? h.tagName : '', bang: laHang ? css(bang) : '' });
  }, true);
  // PDF tạo bằng blob (trang xem trước)
  const cu = URL.createObjectURL;
  URL.createObjectURL = function (b) {
    try { if (b instanceof Blob && b.size > 100 && b.size < 40e6) b.slice(0, 5).text().then(t => { if (t.startsWith('%PDF')) {
      const r = new FileReader(); r.onload = () => gui({ k: 'file', b64: r.result.split(',')[1] }); r.readAsDataURL(b) } }) } catch (e) {}
    return cu.apply(this, arguments) };
  if (window.top !== window) return;
  const ve = () => {
    if (!document.body || document.getElementById('hdmax-bar')) return;
    const o = document.createElement('div'); o.id = 'hdmax-bar'; const s = o.attachShadow({ mode: 'open' });
    Object.assign(o.style, { position: 'fixed', right: '14px', bottom: '14px', zIndex: 2147483647 });
    const w = document.createElement('div');
    Object.assign(w.style, { background: '#0d47a1', color: '#fff', padding: '12px 14px', borderRadius: '10px', font: '14px/1.45 Segoe UI,Arial', width: '330px', boxShadow: '0 6px 24px rgba(0,0,0,.35)' });
    const t = document.createElement('div'); t.id = 't'; t.textContent = window.__hdChu || 'HDMAX đang chờ…'; t.style.whiteSpace = 'pre-line'; w.append(t);
    const h = document.createElement('div'); Object.assign(h.style, { marginTop: '10px', display: 'flex', gap: '8px' });
    for (const [n, k, m] of [['⬇ Tải tất cả', 'tat', '#2e7d32'], ['■ Dừng', 'dung', '#8d6e00'], ['✔ Xong', 'xong', '#455a64']]) {
      const b = document.createElement('button'); b.textContent = n; b.id = k;
      Object.assign(b.style, { background: m, color: '#fff', border: 0, borderRadius: '6px', padding: '8px 10px', font: '600 13px Segoe UI,Arial', cursor: 'pointer' });
      b.onclick = ev => { ev.stopPropagation(); gui({ k }) }; h.append(b) }
    w.append(h); s.append(w); document.documentElement.append(o) };
  window.__hdNoi = c => { window.__hdChu = c; ve(); const o = document.getElementById('hdmax-bar'); if (o) o.shadowRoot.getElementById('t').textContent = c };
  document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', ve) : ve();
})()"""

# liệt kê các dòng của bảng mẫu; không có mẫu thì tìm dòng có nút "PDF"
JS_DONG = r"""m => {
  const an = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const theo = (h, d) => { let e = h; for (const i of d) { e = e.children[i]; if (!e) return null } return e };
  let ds = [];
  if (m) { let b = null; try { b = document.querySelector(m.bang) } catch (e) {}
    if (b) ds = [...b.children].filter(h => h.tagName === m.the_hang && !h.querySelector('th')).map(h => [h, theo(h, m.duong)]).filter(x => x[1] && x[1].tagName === m.the) }
  else for (const h of document.querySelectorAll('tbody tr, [role=row]')) {
    const e = [...h.querySelectorAll('a,button,input,[onclick],img,i,svg')].find(x => an(x) &&
      /pdf/i.test([x.innerText, x.title, x.value, x.getAttribute('href'), x.getAttribute('src'), x.getAttribute('class'), x.getAttribute('onclick'), x.getAttribute('aria-label')].join(' ')));
    if (e) ds.push([h, e.closest('a,button') || e]) }
  ds = ds.filter(x => an(x[1]));
  document.querySelectorAll('[data-hdmax]').forEach(e => e.removeAttribute('data-hdmax'));
  return ds.map(([h, e], i) => { e.setAttribute('data-hdmax', i); return (h.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400) }) }"""

JS_TIEP = r"""() => {
  const an = e => !!(e.offsetWidth || e.offsetHeight);
  const tat = e => { for (let n = e, i = 0; n && i < 3; n = n.parentElement, i++) if (n.disabled || n.getAttribute('aria-disabled') === 'true' || /(^|[\s_-])disabled(\s|$)/i.test(n.className?.baseVal ?? n.className ?? '')) return true; return false };
  const ds = [...document.querySelectorAll('a,button,[role=button],li,span,input[type=button],input[type=submit]')].filter(e => an(e) && !e.closest('#hdmax-bar'));
  const chu = e => (e.innerText || e.value || '').trim(), nhan = e => [e.title, e.getAttribute('aria-label')].join(' ').trim();
  document.querySelectorAll('[data-hdtiep]').forEach(e => e.removeAttribute('data-hdtiep'));
  const e = ds.find(e => /^(›|>|sau|tiếp|trang sau|tiếp theo|next|next\s*[›>»]|sau\s*[›>»])$/i.test(chu(e))) ||
            ds.find(e => /^(next( page)?|trang (sau|kế|tiếp)|trang tiếp theo|tiếp)$/i.test(nhan(e))) ||
            ds.find(e => /(^|[\s_-])next(\s|$)/i.test(e.className?.baseVal ?? e.className ?? '') && e.closest('[class*=pag]')) ||
            ds.find(e => chu(e) === '»' && !ds.some(x => /^(›|>)$/.test(chu(x))));
  if (!e || tat(e)) return false;
  (e.querySelector('a,button') || e).setAttribute('data-hdtiep', '1'); return true }"""

JS_HTML = r"""() => Object.fromEntries([...document.querySelectorAll('[data-hdmax]')].map(e => {
  const i = e.getAttribute('data-hdmax'), h = (e.closest('tr,[role=row],li') || e).cloneNode(true);
  h.querySelectorAll('[data-hdmax]').forEach(x => x.removeAttribute('data-hdmax')); h.removeAttribute('data-hdmax');
  h.querySelectorAll('a[href]').forEach(a => { a.setAttribute('href', new URL(a.getAttribute('href'), document.baseURI).href) });
  return [i, h.outerHTML] }))"""

# tải song song ngay trong trang (dùng phiên đăng nhập đang có)
JS_LAY = r"""us => Promise.all(us.map(async u => { try {
  const c = new AbortController(), h = setTimeout(() => c.abort(), 60000);
  const r = await fetch(u, { credentials: 'include', signal: c.signal }), b = await r.blob(); clearTimeout(h);
  if (!r.ok || !(await b.slice(0, 5).text()).startsWith('%PDF')) return null;
  const cd = r.headers.get('content-disposition') || '', m = /filename="?([^";]+)/i.exec(cd);
  const s = await new Promise(k => { const f = new FileReader(); f.onload = () => k(f.result.split(',')[1]); f.readAsDataURL(b) });
  return [s, m ? m[1] : ''] } catch (e) { return null } }))"""
SONG_SONG = 4


def _manh(html):
    """Cắt HTML 1 dòng thành các mảnh giá trị (mã, số, tham số…) theo thứ tự."""
    return re.findall(r"[\w\-.%+=/:]+|[^\w\s]", html.replace("&amp;", "&"))


def suy_link(mau, html):
    """mau: [(html dòng, link PDF đã tải)] của ≥2 dòng. Trả link PDF cho dòng `html`, hoặc None nếu không suy ra chắc chắn."""
    if len(mau) < 2:
        return None
    (h1, u1), (h2, u2) = mau[-2], mau[-1]
    a, b, c = _manh(h1), _manh(h2), _manh(html)
    if not (len(a) == len(b) == len(c)) or u1 == u2:
        return None
    ds = sorted({(x, y, z) for x, y, z in zip(a, b, c) if x != y and x in u1 and y in u2}, key=lambda t: -len(t[0]))

    # thay dần từng mảnh khác nhau (dài trước) bằng dấu giữ chỗ tới khi hai link thành cùng một khuôn
    dung = []
    for n, t in enumerate(ds):
        if u1 == u2:
            break
        v1, v2 = u1.replace(t[0], chr(0xE000 + n)), u2.replace(t[1], chr(0xE000 + n))
        if v1 == u1 or v1.count(chr(0xE000 + n)) != v2.count(chr(0xE000 + n)):
            continue  # số lần xuất hiện khác nhau -> mảnh trùng ngẫu nhiên
        u1, u2 = v1, v2
        dung.append((chr(0xE000 + n), t[2]))
    if u1 != u2 or not dung:
        return None
    for o, v in dung:
        u1 = u1.replace(o, v)
    return u1


HD = ("1. Đăng nhập, mở danh sách hóa đơn cần lấy.\n"
      "2. Bấm tải PDF thử 1 hóa đơn trong danh sách.\n"
      "3. Bấm “Tải tất cả” – app tự làm các dòng còn lại.")


class PhienWeb:
    def __init__(self, profile, luu, da_co=None, log=print, tk="", mk="", hoc_file=None):
        self.tk, self.mk, self.hoc_file, self.da_dien, self.da_gui = tk, mk, hoc_file, set(), False
        self.profile, self.luu, self.da_co, self.log = profile, luu, da_co or (lambda t: False), log
        os.makedirs(luu, exist_ok=True)
        self.bam, self.mau, self.lenh = [], None, []
        self.dem, self.tong_bat, self.dung, self.chay = 0, 0, False, False
        self.bam_hash = set(re.findall(r"_([0-9a-f]{10})\.\w+$", "\n".join(os.listdir(luu)), re.M))
        self.ctx = None
        self.url_pdf = ""
        self.treo = []  # PDF thấy qua mạng nhưng chưa đọc được: chờ xem có tự tải về không, không thì mới tải lại

    # ---------- bắt file ----------
    def _giu(self, b, ten=""):
        if not b or len(b) > TOI_DA:
            return
        if b[:1024].lstrip()[:4] == b"%PDF":
            duoi = "pdf"
        elif b[:2] == b"PK" and not re.search(r"\.(xlsx|docx)$", ten, re.I):
            duoi = "zip"
        elif b[:300].lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<") and b"<HDon" in b[:4000]:
            duoi = "xml"
        else:
            return
        self.tong_bat += 1
        if duoi == "pdf" and not self.chay:  # tải tay thành công -> học chuỗi thao tác từ lần bấm trong dòng gần nhất
            i = next((i for i in range(len(self.bam) - 1, -1, -1) if self.bam[i]["hang"]), None)
            if i is not None and time.time() - self.bam[i]["luc"] < 120:
                self.mau = self.bam[i:i + 5]
                self._luu_mau()
        h = hashlib.sha1(b).hexdigest()[:10]
        if h in self.bam_hash:
            return
        self.bam_hash.add(h)
        goc = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", os.path.splitext(os.path.basename(ten))[0])[:60] or "hoa_don"
        with open(os.path.join(self.luu, f"{goc}_{h}.{duoi}"), "wb") as f:
            f.write(b)
        self.dem += 1
        self.log(f"  + {goc}.{duoi} ({len(b) // 1024} KB)")

    def _nghe(self, resp):
        try:
            hd = resp.headers or {}
            cd0 = hd.get("content-disposition", "")
            ct, cd = hd.get("content-type", "").lower(), cd0.lower()
            if not ("application/pdf" in ct or "application/zip" in ct or re.search(r"\.(pdf|xml|zip)", cd)):
                return
            try:
                b = resp.body()
            except Exception:
                b = b""
            m = re.search(r'filename="?([^";]+)', cd0, re.I)
            ten = m.group(1) if m else resp.url.split("?")[0].rsplit("/", 1)[-1]
            if "pdf" in ct + cd and resp.request.method == "GET":
                self.url_pdf = resp.url
            if b[:4] != b"%PDF" and "pdf" in ct + cd:
                if resp.request.method == "GET":
                    self.treo.append((time.time(), resp.url, ten))
                return
            self._giu(b, ten)
        except Exception:
            pass

    def _xu_ly_treo(self):
        """Trình xem PDF giữ mất nội dung và sau 3 giây vẫn không có file tải về -> tự tải lại 1 lần."""
        while self.treo and time.time() - self.treo[0][0] > 3:
            _, url, ten = self.treo.pop(0)
            try:
                self._giu(self.ctx.request.get(url, timeout=30000).body(), ten)
            except Exception:
                pass

    def _tai_ve(self, dl):
        try:
            self.treo = []  # chính file này đang được tải về
            self._giu(open(dl.path(), "rb").read(), dl.suggested_filename or "")
        except Exception:
            pass

    def _nhan(self, src, o):
        k = (o or {}).get("k")
        if k == "file":
            try:
                self._giu(base64.b64decode(o.get("b64") or ""))
            except Exception:
                pass
        elif k == "bam":
            self.bam = self.bam[-30:] + [{**o, "luc": time.time(), "page": src["page"], "frame": src["frame"]}]
        elif k == "dung":
            self.dung = True
        elif k in ("tat", "xong"):
            self.lenh.append((k, src["page"]))

    # ---------- nhớ cách tải của từng trang ----------
    def _luu_mau(self):
        try:
            d = json.load(open(self.hoc_file, encoding="utf-8")) if os.path.exists(self.hoc_file) else {}
            d[self.host] = [{**{k: b[k] for k in ("hang", "duong", "css", "the", "the_hang", "bang")},
                             "cung": b["page"] is self.mau[0]["page"]} for b in self.mau]
            json.dump(d, open(self.hoc_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _doc_mau(self):
        try:
            return json.load(open(self.hoc_file, encoding="utf-8")).get(self.host)
        except Exception:
            return None

    # ---------- tự điền đăng nhập ----------
    def _dang_nhap(self, p):
        """Điền tài khoản/mật khẩu đã gán, chỉ trên đúng tên miền đã gán. Tự bấm đăng nhập 1 lần nếu không có captcha."""
        if not (self.tk and self.mk) or p.url in self.da_dien or urllib.parse.urlparse(p.url).netloc.lower() != self.host:
            return
        o_mk = p.locator("input[type=password]:visible")
        if o_mk.count() != 1:  # 0: không phải trang đăng nhập; >1: trang đổi mật khẩu
            return
        self.da_dien.add(p.url)
        co_cap = o_mk.first.evaluate("""(e, tk) => {
          const an = x => x.offsetWidth && !x.disabled && !x.readOnly, f = e.form || document;
          const o = [...f.querySelectorAll('input')].filter(x => an(x) && /^(text|email|tel|number|)$/.test(x.getAttribute('type') || ''));
          const cap = x => /captcha|capcha|verif|xác (nhận|thực)|mã kiểm tra/i.test([x.name, x.id, x.placeholder, x.className].join(' '));
          const truoc = o.filter(x => !cap(x) && (x.compareDocumentPosition(e) & 4)), u = truoc[truoc.length - 1];
          if (u) u.setAttribute('data-hdtk', '1');
          return !u || o.some(x => x !== u) || !!document.querySelector('iframe[src*=captcha i], img[src*=captcha i], canvas[id*=captcha i]') }""")
        o_tk = p.locator("[data-hdtk]")
        if o_tk.count():
            o_tk.first.fill(self.tk)
        o_mk.first.fill(self.mk)
        if co_cap or self.da_gui:
            self.log("Đã điền tài khoản – bạn nhập captcha (nếu có) rồi bấm đăng nhập trên Edge")
        else:
            self.da_gui = True  # chỉ tự bấm 1 lần, tránh sai nhiều lần bị khóa
            self.log("Đã điền tài khoản, đang đăng nhập…")
            o_mk.first.press("Enter")

    # ---------- cửa sổ ----------
    def _mo(self, pw):
        pf = os.path.join(self.profile, "Default", "Preferences")  # PDF: tải về thay vì mở trình xem -> app bắt được chắc chắn
        try:
            c = json.load(open(pf, encoding="utf-8")) if os.path.exists(pf) else {}
            c.setdefault("plugins", {})["always_open_pdf_externally"] = True
            os.makedirs(os.path.dirname(pf), exist_ok=True)
            json.dump(c, open(pf, "w", encoding="utf-8"))
        except Exception:
            pass
        loi = None
        for ch in ("msedge", "chrome", None):
            try:
                return pw.chromium.launch_persistent_context(
                    self.profile, headless=False, accept_downloads=True, no_viewport=True, locale="vi-VN",
                    args=["--start-maximized", "--no-first-run", "--no-default-browser-check", "--disable-blink-features=AutomationControlled"],
                    ignore_default_args=["--enable-automation"], **({"channel": ch} if ch else {}))
            except Exception as e:
                loi = e
        raise RuntimeError(f"Không mở được Edge: {str(loi).splitlines()[0]}")

    def _noi(self, t):
        for p in list(self.ctx.pages):
            try:
                p.evaluate("t => window.__hdNoi && window.__hdNoi(t)", t)
            except Exception:
                pass

    def _trang(self, pg):
        pg.on("download", self._tai_ve)
        pg.on("dialog", lambda d: d.accept() if self.chay else None)

    def chay_phien(self, url):
        from playwright.sync_api import sync_playwright
        self.host = urllib.parse.urlparse(url).netloc.lower()
        nho = bool(self._doc_mau())
        with sync_playwright() as pw:
            self.ctx = self._mo(pw)
            try:
                self.ctx.expose_binding("hdmaxGui", self._nhan)
                self.ctx.add_init_script(JS)
                self.ctx.on("response", self._nghe)
                self.ctx.on("page", self._trang)
                for pg in self.ctx.pages:
                    self._trang(pg)
                p = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
                try:
                    p.goto(url, wait_until="domcontentloaded", timeout=60000)
                except Exception as e:
                    self.log(f"⚠ Trang mở chậm/lỗi: {str(e).splitlines()[0][:150]} – kiểm tra địa chỉ hoặc bấm tải lại trên Edge")
                cu = None
                while self.ctx.pages:
                    kiem_tra()
                    self._xu_ly_treo()
                    while self.lenh:
                        k, pg = self.lenh.pop(0)
                        if k == "xong":
                            return self.dem
                        self._tat_ca(pg)
                        cu = None
                    chu = f"HDMAX đã lấy {self.dem} file.\n" + (
                        "Đã nhớ cách tải. Bấm “Tải tất cả” để tải các dòng còn lại." if self.mau else
                        "App đã biết cách tải ở trang này:\nmở danh sách hóa đơn cần lấy rồi bấm “Tải tất cả”." if nho else HD)
                    trg = (chu, tuple((id(x), x.url) for x in self.ctx.pages))
                    if trg != cu:
                        self._noi(chu)
                        cu = trg
                    for x in list(self.ctx.pages):
                        try:
                            self._dang_nhap(x)
                        except Exception:
                            pass
                    try:
                        self.ctx.pages[0].wait_for_timeout(300)
                    except Exception:  # tab phụ tự đóng sau khi tải -> vẫn làm tiếp ở tab còn lại
                        if not self.ctx.pages:
                            break
                        time.sleep(0.1)
            except DungTai:
                self.log("Đã dừng – ghép các file lấy được")
            except Exception as e:
                if not re.search(r"closed|disconnected", str(e), re.I):  # người dùng đóng cửa sổ Edge = xong
                    raise
            finally:
                try:
                    self.ctx.close()
                except Exception:
                    pass
        return self.dem

    # ---------- lặp cho mọi dòng / mọi trang ----------
    def _cho(self, p, n0, giay):
        het = time.time() + giay
        while time.time() < het:
            if self.tong_bat > n0:
                return True
            if self.dung:
                return False
            kiem_tra()
            self._xu_ly_treo()
            p.wait_for_timeout(200)
        return self.tong_bat > n0

    def _tat_ca(self, pg):
        mau = self.mau
        if not mau and self._doc_mau():  # cách tải đã học từ lần trước
            mau = [{**b, "page": pg if b["cung"] else None, "frame": None} for b in self._doc_mau()]
        trang = (mau[0]["page"] if mau else None) or pg
        khung = [mau[0]["frame"]] if mau and mau[0]["frame"] else list(trang.frames)
        m = {k: mau[0][k] for k in ("bang", "the_hang", "duong", "the")} if mau else None
        self.chay, self.dung = True, False
        ok = bo = loi = 0
        hoc = []
        try:
            f, ds = None, []
            for m, mau in ([(m, mau)] if mau else []) + [(None, None)]:  # mẫu đã học trước, rồi tự nhận nút có chữ PDF
                for f in (khung if m else list(trang.frames)):
                    try:
                        ds = f.evaluate(JS_DONG, m)
                    except Exception:
                        ds = []
                    if ds:
                        break
                if ds:
                    break
            if not ds:
                self.mau = None
                self.log("⚠ Chưa thấy danh sách hóa đơn có nút PDF – bấm tải thử 1 hóa đơn rồi bấm “Tải tất cả”")
                self._noi("Chưa biết nút tải ở trang này.\nHãy bấm tải PDF thử 1 hóa đơn trong danh sách, rồi bấm lại “Tải tất cả”.")
                trang.wait_for_timeout(4000)
                return
            for so_trang in range(1, 501):
                self.log(f"Trang {so_trang}: {len(ds)} dòng")
                lien, nhanh = 0, {}
                try:
                    html = f.evaluate(JS_HTML)
                except Exception:
                    html = {}
                for i, chu in enumerate(ds):
                    kiem_tra()
                    if self.dung:
                        break
                    if self.da_co(chu):
                        bo += 1
                        continue
                    tien_do((i + 1) / len(ds), f"Trang nhà cung cấp: trang {so_trang}, dòng {i + 1}/{len(ds)} · đã tải {ok} · đã có sẵn {bo}"
                            + (f" · lỗi {loi}" if loi else ""))
                    self._noi(f"Trang {so_trang}: dòng {i + 1}/{len(ds)}\nĐã tải {ok} · đã có sẵn {bo} · lỗi {loi}")
                    if i not in nhanh and len(hoc) >= 2:  # đã biết khuôn link -> tải nhiều HĐ cùng lúc
                        lo = [j for j in range(i, len(ds)) if j not in nhanh and not self.da_co(ds[j])][:SONG_SONG]
                        nhanh.update(self._tai_nhanh(f, {j: suy_link(hoc, html.get(str(j), "")) for j in lo}))
                        if not any(nhanh[j] for j in lo):
                            hoc = []  # khuôn không đúng -> quay lại bấm từng dòng
                    if nhanh.get(i):
                        ok, lien = ok + 1, 0
                        continue
                    self.url_pdf = ""
                    if self._mot_dong(trang, f, m, i, mau):
                        ok, lien = ok + 1, 0
                        if self.url_pdf and html.get(str(i)):
                            hoc = (hoc + [(html[str(i)], self.url_pdf)])[-2:]
                    else:
                        loi, lien = loi + 1, lien + 1
                        self.log(f"  – không lấy được: {chu[:90]}")
                    if lien >= 5:
                        self.log("⚠ 5 dòng liền không lấy được – dừng. Bấm tải mẫu lại 1 dòng rồi thử lại")
                        self.dung = True
                    trang.wait_for_timeout(500)
                if self.dung or not self._trang_sau(trang, f, m, ds):
                    break
                ds = f.evaluate(JS_DONG, m)
        finally:
            self.chay = False
            self.bam = []
        self.log(f"Tải tất cả: {ok} file, {bo} HĐ đã có PDF gốc nên bỏ qua" + (f", {loi} dòng lỗi" if loi else ""))
        tien_do(1, f"Đã tải {ok} HĐ từ trang nhà cung cấp – bấm “Xong” trên cửa sổ Edge để ghép")
        self._noi(f"Xong: tải {ok} · đã có sẵn {bo} · lỗi {loi}.\nBấm “Xong” để ghép vào danh sách hóa đơn.")
        trang.wait_for_timeout(2500)

    def _tai_nhanh(self, f, links):
        kq = {j: False for j in links}
        co = [(j, u) for j, u in links.items() if u]
        if not co:
            return kq
        try:
            ra = f.evaluate(JS_LAY, [u for _, u in co])
        except Exception:
            return kq
        for (j, u), x in zip(co, ra):
            if x:
                self._giu(base64.b64decode(x[0]), x[1] or u.split("?")[0].rsplit("/", 1)[-1])
                kq[j] = True
        self.treo = []
        return kq

    def _mot_dong(self, p, f, m, i, mau):
        n0, cac_trang = self.tong_bat, list(self.ctx.pages)
        try:
            if not f.locator(f"[data-hdmax='{i}']").count():  # bảng vẽ lại sau mỗi lần bấm -> đánh dấu lại
                f.evaluate(JS_DONG, m)
            f.locator(f"[data-hdmax='{i}']").first.click(timeout=8000)
            for b in (mau or [])[1:]:  # các nút bấm tiếp theo (hộp thoại / tab mới)
                if self._cho(p, n0, 1):
                    break
                moi = [x for x in self.ctx.pages if x not in cac_trang]
                if b["page"] is p:
                    noi = b["frame"] if b["frame"] and not b["frame"].is_detached() else f
                elif moi:
                    noi = moi[-1].main_frame
                else:
                    continue
                noi.locator(b["css"]).first.click(timeout=8000)
            return self._cho(p, n0, 20)
        except DungTai:
            raise
        except Exception:
            return self.tong_bat > n0
        finally:
            for x in list(self.ctx.pages):
                if x not in cac_trang:
                    try:
                        x.close()
                    except Exception:
                        pass
            if mau and len(mau) > 1:  # đóng hộp thoại của dòng vừa xong
                try:
                    p.keyboard.press("Escape")
                    p.wait_for_timeout(300)
                except Exception:
                    pass

    def _trang_sau(self, p, f, m, cu):
        try:
            if not f.evaluate(JS_TIEP):
                return False
            f.locator("[data-hdtiep]").first.click(timeout=6000)
        except Exception:
            return False
        for _ in range(30):
            kiem_tra()
            p.wait_for_timeout(500)
            try:
                ds = f.evaluate(JS_DONG, m)
            except Exception:
                continue
            if ds and ds != cu:
                return True
        return False
