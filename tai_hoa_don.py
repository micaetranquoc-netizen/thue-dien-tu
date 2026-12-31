"""Tải hóa đơn điện tử từ hoadondientu.gdt.gov.vn (2026).

Cổng thuế dùng tường lửa Akamai chặn chương trình gọi API trực tiếp, nên mọi
yêu cầu được gửi từ bên trong một trình duyệt thật (Edge/Chrome qua Playwright).
API: https://hoadondientu.gdt.gov.vn/api/...

Dòng lệnh:
  python tai_hoa_don.py -u 0101234567 --tu 01/11/2026 --den 30/11/2026 --loai mua
"""
import argparse, base64, zipfile, re, calendar, csv, getpass, json, os, sys, time, urllib.parse, uuid
from datetime import datetime, timedelta, timezone

import captcha
from dieu_khien import kiem_tra, tien_do, DungTai
from bang_ke import tao_bang_ke

SITE = "https://hoadondientu.gdt.gov.vn"
API = SITE + "/api"
DATA = os.environ.get("THUEDIENTU_DATA") or os.path.join(os.path.expanduser("~"), ".thuedientu")
PAGE_SIZE = 50  # cổng trả lỗi 500 với size lớn hơn


class GdtClient:
    """Một trình duyệt (ẩn ngoài màn hình) giữ phiên đăng nhập cổng hóa đơn."""

    def __init__(self, profile_dir, visible=False):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.ctx = self.page = None
        self.token = None
        self.da_hoi = False
        self.query_captcha = True  # cổng (12/2026) cần captcha cho cả tra cứu hóa đơn điện tử
        self._cua_toi, self.spa_q, self.spa_log = set(), None, []
        self.profile_dir, self.visible = profile_dir, visible
        print("Mở cổng hoadondientu.gdt.gov.vn ... (cửa sổ Edge này là trình duyệt làm việc của app,"
              " app tự đăng nhập, bạn không cần thao tác)")
        self._launch()

    def _launch(self):
        args = ["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check",
                "--disable-session-crashed-bubble", "--hide-crash-restore-bubble"]
        if not self.visible:
            args.append("--window-position=-32000,-32000")
        last = None
        self.ctx = None
        for ch in ("msedge", "chrome", None):
            try:
                self.ctx = self.pw.chromium.launch_persistent_context(
                    self.profile_dir, headless=False, args=args, viewport={"width": 1280, "height": 860},
                    locale="vi-VN", **({"channel": ch} if ch else {}))
                break
            except Exception as e:
                last = e
        if not self.ctx:
            raise RuntimeError(f"Không mở được Edge/Chrome: {last}")
        self.ctx_dong = False
        self.ctx.on("request", self._bat)
        self.ctx.on("close", lambda *_: setattr(self, "ctx_dong", True))
        self.page = None
        self._trang()
        self.nguoi_that()

    def _song(self):
        return self.ctx is not None and not self.ctx_dong

    def _trang(self):
        """Luôn có 1 tab còn sống đang ở cổng hóa đơn (Edge có thể tự đóng/khôi phục tab cũ)."""
        if self.page and not self.page.is_closed():
            return self.page
        if not self._song():
            print("  Trình duyệt làm việc bị đóng -> mở lại...")
            self._launch()
            return self.page
        try:
            p = self.ctx.new_page()
        except Exception:
            print("  Trình duyệt làm việc bị đóng -> mở lại...")
            self._launch()
            return self.page
        p.on("close", lambda *_: print("  (tab làm việc bị đóng, sẽ mở tab mới)"))
        p.on("crash", lambda *_: print("  (tab làm việc bị lỗi crash)"))
        for _ in range(2):
            try:
                p.goto(SITE + "/", wait_until="domcontentloaded", timeout=60000)
                break
            except Exception as e:
                print(f"  mở trang lỗi: {e}")
                if p.is_closed():
                    p = self.ctx.new_page()
        p.wait_for_timeout(1500)
        self.page = p
        for o in list(self.ctx.pages):  # đóng các tab khác (tab khôi phục, about:blank)
            if o is not p:
                try:
                    o.close()
                except Exception:
                    pass
        if self.token:
            try:
                self.ctx.add_cookies([{"name": "jwt", "value": self.token, "domain": "hoadondientu.gdt.gov.vn",
                                       "path": "/"}])
            except Exception:
                pass
        return p

    def _bat(self, req):
        """Ghi lại request API do chính trang web gửi (để bắt chước đúng)."""
        try:
            if req.resource_type not in ("xhr", "fetch") or req.url in self._cua_toi:
                return
            self.spa_log = (self.spa_log + [(req.method, req.url.split("?")[0])])[-30:]
            if "/invoices/" in req.url and "export" not in req.url:
                self.spa_q = (req.url, dict(req.headers))
        except Exception:
            pass

    def in_spa(self):
        print("  Request trang web gửi:", "; ".join(f"{m} {u}" for m, u in self.spa_log[-12:]) or "(không có)")
        if self.spa_q:
            url, h = self.spa_q
            print("  Trang tra cứu gọi:", re.sub(r"(ckey|cvalue)=[^&]*", r"\1=…", url))
            print("  Header:", {k: v for k, v in h.items() if k.lower() not in ("authorization", "cookie")})
            i = max(url.find("/query/"), url.find("/sco-query/"))
            global API
            if i > 0 and url[:i] != API:
                print(f"  -> đổi địa chỉ API: {API} -> {url[:i]}")
                API = url[:i]

    def close(self):
        for f in (lambda: self.ctx.close(), lambda: self.pw.stop()):
            try:
                f()
            except Exception:
                pass

    # ---- gọi API từ trong trang (đi qua Akamai như trình duyệt thật) ----
    def _headers(self, action, end_point="/tra-cuu/tra-cuu-hoa-don"):
        h = {}
        if self.spa_q:  # chép đúng header trang web thật gửi
            bo = ("authorization", "cookie", "content-length", "host", "request-id", "content-type")
            h = {k: v for k, v in self.spa_q[1].items() if k.lower() not in bo and not k.startswith(":")}
            if action != "Tìm kiếm":
                h.pop("action", None), h.pop("end-point", None)
        h.setdefault("Accept", "application/json, text/plain, */*")
        h.setdefault("accept-language", "vi")
        h.setdefault("action", urllib.parse.quote(action))
        h.setdefault("end-point", end_point)
        h["request-id"] = uuid.uuid4().hex[:16]
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        return h

    def fetch(self, url, action, method="GET", body=None, binary=False, end_point="/tra-cuu/tra-cuu-hoa-don",
              timeout_ms=60000):
        h = self._headers(action, end_point)
        if body is not None:
            h["Content-Type"] = "application/json"
        for lan in range(3):
            try:
                self._trang()
                self._cua_toi.add(url)
                return self._eval_fetch(url, method, h, body, binary, timeout_ms)
            except RuntimeError:
                raise
            except Exception as e:
                m = str(e).lower()
                if "closed" not in m and "destroyed" not in m and "navigat" not in m:
                    raise
                print(f"  trang làm việc bị gián đoạn ({str(e)[:80]}), thử lại...")
                time.sleep(2)
        raise RuntimeError("Trình duyệt làm việc bị đóng liên tục. Đừng đóng cửa sổ Edge khi đang tải.")

    def _eval_fetch(self, url, method, h, body, binary, timeout_ms):
        return self.page.evaluate("""async (a) => {
            try {
              const r = await fetch(a.url, {method: a.method, credentials: 'include', headers: a.h,
                  body: a.body, signal: AbortSignal.timeout(a.t)});
              if (a.binary) {
                const u = new Uint8Array(await r.arrayBuffer()); let s = '';
                for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
                return {status: r.status, b64: btoa(s)};
              }
              const hd = {}; if (r.status >= 400) r.headers.forEach((v, k) => { if (k != 'set-cookie') hd[k] = v; });
              return {status: r.status, body: await r.text(), hd};
            } catch (e) { return {status: 0, err: String(e)}; }
        }""", {"url": url, "method": method, "h": h, "body": json.dumps(body) if body is not None else None,
               "binary": binary, "t": timeout_ms})

    # ---- captcha ----
    def get_captcha(self):
        for att in range(6):
            r = self.fetch(API + "/captcha", "Lấy captcha", end_point="/")
            if r.get("status") != 429:
                break
            cho = (10, 20, 30, 45, 60, 60)[att]
            print(f"  cổng báo gọi quá nhanh (429), chờ {cho}s...")
            time.sleep(cho)
        if r.get("status") != 200:
            raise RuntimeError(f"Lấy captcha lỗi HTTP {r.get('status')} {r.get('err') or r.get('body', '')[:200]}")
        j = json.loads(r["body"])
        return j["key"], j["content"]

    def svg_png(self, svg):
        p = self.ctx.new_page()
        try:
            p.set_content("<html><body style='margin:0;background:#fff'><div id=c style='display:inline-block;"
                          "zoom:2'>%s</div></body></html>" % svg)
            p.wait_for_timeout(100)
            return p.locator("#c").screenshot()
        finally:
            p.close()

    def solve(self, svg, tries_left):
        """Trả (mã, nguồn). Ký tự đã học lấy từ bảng; ký tự chưa biết đọc bằng OCR;
        OCR không được -> hỏi người dùng."""
        code = captcha.solve(svg, interactive=False)
        if code:
            return code, "bảng"
        if tries_left > 1:
            ocr = captcha.ocr(self.svg_png(svg))
            if ocr and len(ocr) >= 4:
                return captcha.merge(svg, ocr), "ocr"
        return captcha.ask_user(svg), "người dùng"

    def an(self):
        """Thu nhỏ cửa sổ làm việc (người dùng không cần thao tác trên đó)."""
        try:
            s = self.ctx.new_cdp_session(self.page)
            w = s.send("Browser.getWindowForTarget")["windowId"]
            s.send("Browser.setWindowBounds", {"windowId": w, "bounds": {"windowState": "minimized"}})
        except Exception:
            pass

    def nguoi_that(self, giay=3):
        """Di chuột/cuộn trang như người dùng thật để lớp chống bot của cổng chấp nhận."""
        import random
        try:
            for _ in range(int(giay * 4)):
                self.page.mouse.move(random.randint(50, 1200), random.randint(80, 800), steps=random.randint(5, 15))
                if random.random() < 0.3:
                    self.page.mouse.wheel(0, random.choice((-200, 200)))
                self.page.wait_for_timeout(random.randint(150, 350))
        except Exception:
            pass

    def mo_tra_cuu(self):
        try:
            self._trang()
            self.page.goto(SITE + "/tra-cuu/tra-cuu-hoa-don", wait_until="domcontentloaded", timeout=60000)
            self.page.wait_for_timeout(2500)
        except Exception as e:
            print(f"  mở trang tra cứu lỗi: {e}")
        self.nguoi_that()

    def show(self):
        try:
            s = self.ctx.new_cdp_session(self.page)
            w = s.send("Browser.getWindowForTarget")["windowId"]
            s.send("Browser.setWindowBounds", {"windowId": w, "bounds": {"windowState": "normal"}})
            s.send("Browser.setWindowBounds", {"windowId": w, "bounds": {"left": 60, "top": 40,
                                                                         "width": 1366, "height": 900}})
        except Exception:
            pass
        try:
            self.page.bring_to_front()
        except Exception:
            pass

    def _jwt(self):
        try:
            for c in self.ctx.cookies(SITE):
                if c["name"] == "jwt" and c["value"]:
                    return urllib.parse.unquote(c["value"]).strip('"')
        except Exception:
            pass
        try:  # một số phiên bản trang lưu token trong localStorage/sessionStorage
            t = self.page.evaluate("""() => { for (const st of [localStorage, sessionStorage])
                for (let i = 0; i < st.length; i++) { const v = st.getItem(st.key(i)) || '';
                  const m = v.match(/eyJ[\\w-]+\\.[\\w-]+\\.[\\w-]+/); if (m) return m[0]; } return null; }""")
            if t:
                return t
        except Exception:
            pass
        return None

    def login(self, user, pwd, tries=6):
        # 2) tự đăng nhập qua API
        try:
            return self._login_api(user, pwd, tries)
        except RuntimeError as e:
            if "Sai tài khoản" in str(e):
                raise
            print(f"Tự đăng nhập không được: {e}")
        # 3) người dùng đăng nhập trực tiếp trên cửa sổ trình duyệt
        self.login_tay(user)

    def login_tay(self, user, cho=600):
        print("\n>>> Mở cửa sổ Edge: hãy ĐĂNG NHẬP trực tiếp trên trang hoadondientu (MST %s)." % user)
        print("    App tự nhận khi đăng nhập xong (tối đa 10 phút).")
        try:
            self._trang()
            self.page.goto(SITE + "/", wait_until="domcontentloaded", timeout=60000)
        except Exception:
            pass
        self.show()
        t0 = time.time()
        while time.time() - t0 < cho:
            t = self._jwt()
            if t:
                self.token = t
                print("Đăng nhập OK (người dùng đăng nhập trên trang)")
                return
            time.sleep(1.5)
        raise RuntimeError("Hết thời gian chờ đăng nhập trên trang hoadondientu.")

    def _login_api(self, user, pwd, tries=6):
        for i in range(tries):
            key, svg = self.get_captcha()
            code, src = self.solve(svg, tries - i)
            r = self.fetch(API + "/security-taxpayer/authenticate", "Đăng nhập", method="POST", end_point="/",
                           body={"username": user, "password": pwd, "cvalue": code, "ckey": key})
            body = r.get("body") or ""
            if r.get("status") in (200, 201):
                try:
                    self.token = json.loads(body).get("token")
                except ValueError:
                    self.token = None
            if self.token:
                captcha.learn(svg, code)  # captcha đúng -> học mẫu chữ cho lần sau
                try:
                    self.ctx.add_cookies([{"name": "jwt", "value": self.token, "domain": "hoadondientu.gdt.gov.vn",
                                           "path": "/"}])
                except Exception:
                    pass
                print(f"Đăng nhập OK (captcha {code}, {src})")
                self.mo_tra_cuu()
                return
            msg = body
            try:
                msg = json.loads(body).get("message") or body
            except ValueError:
                pass
            print(f"Lần {i + 1}: captcha {code} ({src}) -> HTTP {r.get('status')} {r.get('err') or msg[:200]}")
            low = msg.lower()
            if r.get("status") == 403 and "captcha" not in low:
                raise RuntimeError("Cổng thuế chặn truy cập (403). Thử mở hoadondientu.gdt.gov.vn bằng Edge xem có vào được không.")
            if ("mật khẩu" in low or "password" in low or "tài khoản" in low) and "captcha" not in low and "mã" not in low:
                raise RuntimeError(f"Sai tài khoản/mật khẩu hóa đơn: {msg[:200]} – sửa trong Quản lý MST.")
            time.sleep(20 if r.get("status") == 429 else 2)
        raise RuntimeError("Đăng nhập hóa đơn thất bại sau nhiều lần (captcha).")

    # ---- tra cứu & xuất XML ----
    def query(self, fam, kind, t1, t2, extra=""):
        """Hóa đơn có ngày lập (giờ VN) trong [t1, t2]. Cổng lọc theo giờ UTC nên tra rộng từ ngày t1-1."""
        a, b = f"{t1:%Y-%m-%d}", f"{t2:%Y-%m-%d}"
        if (t2 - t1).days >= 9:  # cổng chặn khoảng > 1 tháng: tra đúng kỳ, ngày bù UTC (t1-1) tra riêng
            ds = self._query(fam, kind, t1, t2, extra)
            time.sleep(2)
            ds += self._query(fam, kind, t1 - timedelta(days=1), t1 - timedelta(days=1), extra)
        else:
            ds = self._query(fam, kind, t1 - timedelta(days=1), t2, extra)
        return [x for x in ds if a <= ngay_vn(x.get("tdlap")) <= b]

    def _query(self, fam, kind, t1, t2, extra=""):
        search = f"tdlap=ge={t1:%d/%m/%Y}T00:00:00;tdlap=le={t2:%d/%m/%Y}T23:59:59{extra}"
        out, state = [], None
        while True:
            sort = "tdlap:desc"  # cổng (12/2026) chặn 429 khi sắp xếp nhiều trường
            url = (f"{API}/{fam}/invoices/{kind}?sort={sort}&size={PAGE_SIZE}"
                   f"&search={urllib.parse.quote(search)}")
            if state:
                url += "&state=" + urllib.parse.quote(state)
            r = None
            for att in range(6):
                kiem_tra()
                u = url
                if fam == "sco-query" or att > 0 or self.query_captcha:  # cổng có thể đòi captcha cho mỗi lần tra
                    key, svg = self.get_captcha()
                    code, _ = self.solve(svg, 6 - att)
                    u += f"&ckey={urllib.parse.quote(key)}&cvalue={urllib.parse.quote(code)}"
                r = self.fetch(u, "Tìm kiếm")
                if fam == "query" and r.get("status") == 200 and "&ckey=" in u:
                    self.query_captcha = True  # lần sau gửi captcha ngay
                if r.get("status") == 200:
                    break
                st = r.get("status")
                if st == 500 and "sắp xếp" in (r.get("body") or ""):
                    url = url.replace(f"sort={sort}", "sort=tdlap:desc")
                    sort = "tdlap:desc"
                if st not in (0, 400, 429, 500, 502, 503, 504):
                    break
                if st == 429 and att == 1 and sort != "tdlap:desc":
                    url = url.replace(f"sort={sort}", "sort=tdlap:desc")
                    sort = "tdlap:desc"
                if st == 429:
                    print(f"  cổng chặn (429) lần {att + 1}: {(r.get('body') or r.get('err') or '')[:150]}")
                    if att == 0:
                        print(f"    header trả về: {r.get('hd')}")
                    if att == 2 and not self.da_hoi:
                        self.da_hoi = True
                        self.show()
                        input("Cổng thuế đang chặn tra cứu tự động.\nTrên cửa sổ Edge vừa hiện ra: vào Tra cứu > Tra cứu hóa đơn,"
                              " bấm Tìm kiếm 1 lần (nếu trang bắt đăng nhập thì đăng nhập), rồi quay lại đây bấm Gửi.")
                        t = self._jwt()
                        if t:
                            self.token = t
                        self.in_spa()
                    else:
                        time.sleep((5, 10, 15, 20, 30, 40)[att])
                        if att >= 1:
                            self.mo_tra_cuu()
                else:
                    time.sleep(2 * (att + 1))
            time.sleep(2.5)  # giãn nhịp giữa các trang
            if r.get("status") != 200:
                raise RuntimeError(f"HTTP {r.get('status')} {r.get('err') or (r.get('body') or '')[:200]}")
            j = json.loads(r["body"])
            datas = j.get("datas") or []
            for d in datas:
                d["_pre"] = fam
            out += datas
            state = j.get("state")
            if not state or not datas:
                return out

    def _xml_url(self, it):
        q = urllib.parse.urlencode({k: it.get(k) or "" for k in ("nbmst", "khhdon", "shdon", "khmshdon")})
        return f"{API}/{it.get('_pre', 'query')}/invoices/export-xml?{q}"

    def detail(self, it):
        """JSON chi tiết hóa đơn trên cổng (có 'thông tin khác' người bán khai: mã tra cứu, link tra cứu…)."""
        q = urllib.parse.urlencode({k: it.get(k) or "" for k in ("nbmst", "khhdon", "shdon", "khmshdon")})
        for att in range(4):
            kiem_tra()
            r = self.fetch(f"{API}/{it.get('_pre', 'query')}/invoices/detail?{q}", "Xem hóa đơn")
            st = r.get("status")
            if st == 200 and (r.get("body") or "").strip().startswith("{"):
                return r["body"], 200
            if st == 429:
                time.sleep((10, 20, 40, 60)[att])
                continue
            return None, st
        return None, 429

    def export_xml_many(self, items, conc=4, gian=0):
        """Tải XML song song (conc luồng, mỗi luồng nghỉ gian ms giữa 2 lần gọi).
        Trả list bytes | None, số lần bị 429, list mã HTTP."""
        urls = [self._xml_url(it) for it in items]
        hs = [self._headers("Xuất xml") for _ in urls]
        self._trang()
        self._cua_toi.update(urls)
        try:
            res = self.page.evaluate("""async (a) => {
                const res = new Array(a.urls.length); let i = 0;
                async function w() {
                  while (i < a.urls.length) {
                    const k = i++;
                    if (a.g) await new Promise(r => setTimeout(r, a.g));
                    try {
                      const r = await fetch(a.urls[k], {headers: a.hs[k], credentials: 'include',
                                                        signal: AbortSignal.timeout(90000)});
                      if (r.status != 200) { res[k] = {status: r.status}; continue; }
                      const u = new Uint8Array(await r.arrayBuffer()); let s = '';
                      for (let j = 0; j < u.length; j += 0x8000) s += String.fromCharCode.apply(null, u.subarray(j, j + 0x8000));
                      res[k] = {status: 200, b64: btoa(s)};
                    } catch (e) { res[k] = {status: 0}; }
                  }
                }
                await Promise.all(Array.from({length: a.c}, w));
                return res;
            }""", {"urls": urls, "hs": hs, "c": conc, "g": int(gian)})
        except Exception as e:
            print(f"  lỗi tải song song: {str(e)[:100]}")
            return [None] * len(items), 0, [0] * len(items)
        out, n429, st = [], 0, []
        for r in res:
            data = base64.b64decode(r["b64"]) if r and r.get("b64") else b""
            out.append(data if data[:2] == b"PK" else None)
            st.append((r or {}).get("status", 0))
            n429 += bool(r and r.get("status") == 429)
        return out, n429, st

    def export_xml(self, it):
        """Trả (bytes | None, mã HTTP cuối)."""
        q = urllib.parse.urlencode({k: it.get(k) or "" for k in ("nbmst", "khhdon", "shdon", "khmshdon")})
        khac = 0
        for att in range(5):
            kiem_tra()
            r = self.fetch(f"{API}/{it.get('_pre', 'query')}/invoices/export-xml?{q}", "Xuất xml", binary=True)
            st = r.get("status")
            if st == 200 and r.get("b64"):
                data = base64.b64decode(r["b64"])
                if data[:2] == b"PK":
                    return data, 200
            if st == 429:
                time.sleep((10, 20, 30, 45, 60)[att])
                continue
            khac += 1
            if khac >= 2:  # cổng trả lỗi cố định (vd HĐ không mã không có XML) -> khỏi thử tiếp
                return None, st
            time.sleep(2)
        return None, st


def ngay_vn(s):
    """tdlap của cổng là giờ UTC (vd 2026-11-30T17:00:00 = 01/12 giờ VN) -> 'YYYY-MM-DD' giờ Việt Nam."""
    if not s:
        return ""
    s = re.sub(r"(\.\d{1,6})\d*", r"\1", str(s).strip())
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00") if "+" in s or "Z" in s else s[:19])
    except ValueError:
        return s[:10]
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return f"{d + timedelta(hours=7):%Y-%m-%d}"


CLIENT = None


class LoiDangNhap(Exception):
    """Không đăng nhập được -> dừng cả lượt tải (không thử lại từng kỳ)."""


def close():
    global CLIENT
    if CLIENT:
        CLIENT.close()
        CLIENT = None


def thang(tu, den, max_days=0):
    """Cắt khoảng ngày theo tháng (và tối đa max_days ngày nếu có)."""
    while tu <= den:
        cuoi = min(tu.replace(day=calendar.monthrange(tu.year, tu.month)[1]), den)
        if max_days:
            cuoi = min(cuoi, tu + timedelta(days=max_days - 1))
        yield tu, cuoi
        tu = cuoi + timedelta(days=1)


def run(a, pwd):
    global CLIENT
    tu, den = (datetime.strptime(x, "%d/%m/%Y") for x in (a.tu, a.den))
    if not getattr(a, "skip_login", False):
        close()

    class _Lazy:  # chỉ mở Edge + đăng nhập khi thật sự cần gọi cổng thuế
        def __getattr__(self, name):
            global CLIENT
            if CLIENT is None:
                prof = os.path.join(DATA, "profiles_hd", a.user)
                os.makedirs(prof, exist_ok=True)
                CLIENT = GdtClient(prof, visible=getattr(a, "hien", False))
                try:
                    CLIENT.login(a.user, pwd)
                except Exception as e:
                    close()
                    raise LoiDangNhap(str(e)) from None
            return getattr(CLIENT, name)
    c = _Lazy()
    kind = "sold" if a.loai == "ban" else "purchase"

    if kind == "purchase":  # cổng tách hóa đơn mua vào theo kết quả kiểm tra
        nhom_tra = [("Có mã", "query", 0, ";ttxly==5"), ("Không mã", "query", 0, ";ttxly==6"),
                    ("Máy tính tiền", "query", 0, ";ttxly==8"), ("Máy tính tiền", "sco-query", 9, "")]
    else:
        nhom_tra = [("Có mã + Không mã", "query", 0, ""), ("Máy tính tiền", "sco-query", 9, "")]
    key = lambda x: (x.get("nbmst"), x.get("khmshdon"), x.get("khhdon"), x.get("shdon"))
    os.makedirs(a.out, exist_ok=True)
    thieu = getattr(a, "thieu", False)
    cp = os.path.join(a.out, "da_tra_cuu.json")  # các khoảng ngày đã tra đủ
    cache = json.load(open(cp, encoding="utf-8")) if os.path.exists(cp) else {}
    jp0 = os.path.join(a.out, f"danh_sach_{a.loai}.json")
    cu0 = json.load(open(jp0, encoding="utf-8")) if thieu and os.path.exists(jp0) else []

    kstr = lambda x: "|".join(str(v) for v in key(x))
    cu_map = {kstr(x): x for x in cu0}

    gom, loi_tra, bo_qua = {}, [], 0
    w_q = 0.3 if not a.khong_xml else 1.0  # tỉ trọng phần tra cứu trên thanh %
    n_k = sum(len(list(thang(tu, den, m))) for _, _, m, _ in nhom_tra) or 1
    k_i = 0
    for ten, fam, max_days, extra in nhom_tra:
        dem = 0
        for t1, t2 in thang(tu, den, max_days):
            kiem_tra()
            tien_do(w_q * k_i / n_k, f"Tra cứu {ten} {t1:%d/%m}-{t2:%d/%m/%Y}")
            k_i += 1
            ck = f"v2|{a.loai}|{fam}{extra}|{t1:%Y-%m-%d}|{t2:%Y-%m-%d}"
            o = cache.get(ck) or {}
            ks = o.get("keys") if isinstance(o, dict) else None
            # danh sách từng khoảng lưu riêng -> bị dừng giữa chừng thì lần sau vẫn dùng lại được
            f_k = os.path.join(a.out, "_tra", re.sub(r"[^\w.-]", "_", ck) + ".json")
            du = thieu and ks is not None and o.get("luc", "") >= f"{t2 + timedelta(days=15):%Y-%m-%d}"
            if du and not all(k in cu_map for k in ks) and os.path.exists(f_k):
                try:
                    for x in json.load(open(f_k, encoding="utf-8")):
                        cu_map.setdefault(kstr(x), x)
                except Exception:
                    pass
            if du and all(k in cu_map for k in ks):
                items = [cu_map[k] for k in ks]  # kỳ đã tra đủ -> dùng lại danh sách đã lưu
                bo_qua += 1
            else:
                try:
                    for lan in range(3):  # cổng hay lỗi/chặn tạm thời -> tự thử lại 2 lần trước khi báo lỗi
                        try:
                            items = c.query(fam, kind, t1, t2, extra)
                            break
                        except (DungTai, LoiDangNhap):
                            raise
                        except Exception as e:
                            if lan == 2:
                                raise
                            print(f"  {ten} {t1:%d/%m}-{t2:%d/%m}: lỗi {type(e).__name__} – thử lại lần {lan + 2} sau {10 * (lan + 1)}s")
                            for _ in range(10 * (lan + 1)):
                                kiem_tra()
                                time.sleep(1)
                    os.makedirs(os.path.dirname(f_k), exist_ok=True)
                    json.dump(items, open(f_k, "w", encoding="utf-8"), ensure_ascii=False)
                    cache[ck] = {"luc": f"{datetime.now():%Y-%m-%d}", "keys": [kstr(x) for x in items]}
                    json.dump(cache, open(cp, "w", encoding="utf-8"), indent=0)
                except (DungTai, LoiDangNhap):
                    raise
                except Exception as e:  # lỗi 1 kỳ không làm hỏng cả lần tải
                    print(f"  {ten} ({fam}{extra}) {t1:%d/%m}-{t2:%d/%m}: lỗi {type(e).__name__}: {str(e)[:300]}")
                    loi_tra.append(f"{ten} {t1:%d/%m}-{t2:%d/%m}")
                    continue
                time.sleep(4)  # giãn nhịp để cổng không chặn 429
            for it in items:
                gom.setdefault(key(it), it)
            dem += len(items)
        print(f"  {ten}{' [' + extra.strip(';') + ']' if extra else ''}: {dem} hóa đơn")
    ds = list(gom.values())
    if bo_qua:
        print(f"  (bỏ qua {bo_qua} khoảng ngày đã tải đủ trước đó – dùng lại danh sách đã lưu)")
    for it in ds:
        tt = it.get("ttxly")
        it["nhom"] = ("Máy tính tiền" if it.get("_pre") == "sco-query" or tt == 8
                      else "Không mã" if tt == 6 else "Có mã")
    for it in ds:
        it["ngay_lap"] = ngay_vn(it.get("tdlap"))
    cn = {}
    for it in ds:  # đếm theo MST của công ty mình: trụ sở / từng chi nhánh
        m = str(it.get("nmmst" if a.loai == "mua" else "nbmst") or "(trống)")
        cn[m] = cn.get(m, 0) + 1
    if any("-" in m for m in cn):
        print("  Theo MST trụ sở/chi nhánh: " + ", ".join(f"{m}: {n}" for m, n in sorted(cn.items())))
    thong_ke = {n: sum(1 for x in ds if x["nhom"] == n) for n in ("Có mã", "Không mã", "Máy tính tiền")}

    os.makedirs(a.out, exist_ok=True)
    cols = ["nbmst", "nbten", "nmmst", "nmten", "khmshdon", "khhdon", "shdon", "tdlap",
            "ngay_lap", "tgtcthue", "tgtthue", "tgtttbso", "tthai", "ttxly", "nhom"]
    csv_path = os.path.join(a.out, f"danh_sach_{a.loai}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(ds)
    jp = os.path.join(a.out, f"danh_sach_{a.loai}.json")
    cu = json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else []
    gop = {key(x): x for x in cu}
    gop.update({key(x): x for x in ds})
    json.dump(list(gop.values()), open(jp, "w", encoding="utf-8"), ensure_ascii=False)
    kq = {"loai": a.loai, "tong": len(ds), **thong_ke, "xml_moi": 0, "xml_co_san": 0, "xml_loi": 0,
          "loi_tra": loi_tra}
    if not a.khong_xml:
        xml_dir = os.path.join(a.out, f"xml_{a.loai}")
        os.makedirs(xml_dir, exist_ok=True)
        ten_f = lambda it: f"{it['nbmst']}_{it['khmshdon']}{it['khhdon']}_{it['shdon']}.zip"
        # nhớ các HĐ cổng không có XML (HTTP 500/404...) -> lần sau bỏ qua, 7 ngày mới thử lại
        kx_p = os.path.join(xml_dir, "_khong_co_xml.json")
        try:
            kx = json.load(open(kx_p, encoding="utf-8"))
        except Exception:
            kx = {}
        hom_nay = time.time()
        bo_qua = lambda it: (ten_f(it) in kx and hom_nay - kx[ten_f(it)].get("t", 0) < 7 * 86400)
        can = [it for it in ds if not os.path.exists(os.path.join(xml_dir, ten_f(it)))]
        n_bq = sum(1 for it in can if bo_qua(it))
        can = [it for it in can if not bo_qua(it)]
        kq["xml_co_san"] = len(ds) - len(can) - n_bq
        if n_bq:
            print(f"Bỏ qua {n_bq} HĐ cổng thuế không có XML (đã thử trước đó, 7 ngày sau tự thử lại)")
        co0, tong_x = kq["xml_co_san"], max(len(ds) - n_bq, 1)
        if can:
            print(f"Tải XML: đã có {co0}/{tong_x} từ các lần trước -> tải tiếp {len(can)} HĐ còn thiếu")
        conc, gian, ok_lien, t0, xong, con_lai = 2, 400, 0, time.time(), 0, []
        tran = 4  # số luồng tối đa; bị 429 ở mức nào thì lần sau không vượt mức đó
        for i in range(0, len(can), 24):
            kiem_tra()
            tien_do(w_q + (1 - w_q) * 0.9 * (co0 + xong) / tong_x, f"Tải XML {co0 + xong}/{tong_x}")
            lo = can[i:i + 24]
            datas, n429, sts = c.export_xml_many(lo, conc, gian)
            for it, data, s in zip(lo, datas, sts):
                it["_st"] = s
                if data:
                    open(os.path.join(xml_dir, ten_f(it)), "wb").write(data)
                    kq["xml_moi"] += 1
                elif s in (500, 404, 400) and it.get("ttxly") == 6:  # HĐ không mã: cổng không có XML -> khỏi thử lại
                    kx[ten_f(it)] = {"st": s, "t": hom_nay}
                    kq["xml_loi"] += 1
                else:
                    con_lai.append(it)
            xong += len(lo)
            tg = max(time.time() - t0, 1)
            con_phut = (len(can) - xong) / max(kq['xml_moi'] * 60 / tg, 1)
            print(f"  [{co0 + xong}/{tong_x}] tải mới {kq['xml_moi']} XML · {conc} luồng · ~{kq['xml_moi'] * 60 / tg:.0f} HĐ/phút"
                  + (f" · còn ~{con_phut:.0f} phút" if xong < len(can) else ""))
            if n429:  # cổng chặn -> chậm lại: 1 luồng, giãn nhịp gấp đôi, nghỉ
                tran = max(2, conc - 1) if conc > 2 else 2
                conc, gian, ok_lien = 1, min(gian * 2, 6000), 0
                nghi = 15 + min(n429, 20) * 2
                print(f"  cổng báo quá tải ({n429} lần 429) -> 1 luồng, nghỉ {gian / 1000:.1f}s giữa các lần, chờ {nghi}s")
                for _ in range(nghi):
                    kiem_tra()
                    time.sleep(1)
            else:
                ok_lien += 1
                if ok_lien >= 2:  # 2 lô liền không bị chặn -> tăng tốc từ từ
                    gian = max(300, int(gian * 0.7))
                    conc = min(tran, conc + 1)
                    ok_lien = 0
        n_kx = sum(1 for it in can if it.get("_st") in (500, 404, 400) and it.get("ttxly") == 6)
        if n_kx:
            print(f"  {n_kx} HĐ cổng thuế không có XML (thường là HĐ không mã) – đã ghi nhớ, lần sau không tải lại")
        if con_lai:
            from collections import Counter
            print(f"Thử lại {len(con_lai)} XML chưa tải được (từng cái, chậm để cổng không chặn)... mã lỗi: "
                  + ", ".join(f"{k}×{v}" for k, v in Counter(it.get("_st") for it in con_lai).most_common()))
            if len(con_lai) > 20:
                for _ in range(30):
                    kiem_tra()
                    time.sleep(1)
        loi_ma = {}
        for j, it in enumerate(con_lai, 1):
            kiem_tra()
            tien_do(w_q + (1 - w_q) * (0.9 + 0.1 * j / len(con_lai)), f"Tải lại XML {j}/{len(con_lai)}")
            data, st = c.export_xml(it)
            if data:
                open(os.path.join(xml_dir, ten_f(it)), "wb").write(data)
                kq["xml_moi"] += 1
            else:
                kq["xml_loi"] += 1
                if st in (500, 404, 400):
                    kx[ten_f(it)] = {"st": st, "t": hom_nay}
                nh = f"HTTP {st}" + (" (HĐ không mã)" if it.get("ttxly") == 6 else "")
                loi_ma.setdefault(nh, []).append(ten_f(it))
            time.sleep(1.5)
        try:
            json.dump(kx, open(kx_p, "w", encoding="utf-8"))
        except Exception:
            pass
        for nh, ds_f in loi_ma.items():  # gom lỗi, không in từng dòng
            print(f"  không tải được {len(ds_f)} XML – {nh}: {', '.join(ds_f[:5])}{' …' if len(ds_f) > 5 else ''}")
        if any("không mã" in nh for nh in loi_ma):
            print("  (HĐ không mã: cổng thuế thường không có file XML gốc – xem chi tiết trên cổng hoặc lấy từ người bán)")
        # HĐ cổng không cho xuất XML (HĐ không mã, HĐ của chi nhánh…) -> lấy chi tiết từ màn hình 'Xem hóa đơn'
        kq["ct_moi"] = lay_chi_tiet(c, ds, xml_dir, ten_f, getattr(a, "user", ""), lambda p, t: tien_do(w_q + (1 - w_q) * 0.95, t))
        # mã tra cứu HĐ gốc: XML nhiều NCC không ghi -> lấy 'thông tin khác' trong chi tiết HĐ trên cổng
        if getattr(a, "ma_tc", True) and a.loai == "mua":
            ct_dir = os.path.join(xml_dir, "detail")
            os.makedirs(ct_dir, exist_ok=True)
            ten_j = lambda it: ten_f(it)[:-4] + ".json"

            def co_ma(it):
                z = os.path.join(xml_dir, ten_f(it))
                if not os.path.exists(z):
                    return False
                try:
                    with zipfile.ZipFile(z) as zz:
                        s = b" ".join(zz.read(n) for n in zz.namelist() if n.lower().endswith(".xml")).decode("utf-8", "ignore")
                    return bool(re.search(r"<MSTTCGP>0101243150<", s)) or bool(re.search(
                        r"<TTruong>[^<]*(tra cứu|bí mật|bảo mật|tracuu|lookup|secret|fkey|mã tc)[^<]*</TTruong>\s*<KDLieu>[^<]*</KDLieu>\s*<DLieu>\s*\S", s, re.I))
                except Exception:
                    return False
            can_ct = [it for it in ds if os.path.exists(os.path.join(xml_dir, ten_f(it)))
                      and not os.path.exists(os.path.join(ct_dir, ten_j(it))) and not co_ma(it)]
            can_ct.sort(key=lambda it: str(it.get("tdlap") or ""), reverse=True)  # mới nhất trước
            TOI_DA = 150  # mỗi lần chạy lấy tối đa 150 HĐ (~3 phút), phần còn lại lấy dần ở lần sau
            con_ct = max(0, len(can_ct) - TOI_DA)
            can_ct = can_ct[:TOI_DA]
            if can_ct:
                print(f"Lấy mã tra cứu HĐ gốc: {len(can_ct)} hóa đơn mới nhất"
                      + (f" (còn {con_ct} HĐ lấy dần ở các lần tải sau)" if con_ct else ""))
            n_tk = 0
            for j, it in enumerate(can_ct, 1):
                kiem_tra()
                tien_do(w_q + (1 - w_q) * 0.95, f"Lấy mã tra cứu {j}/{len(can_ct)}")
                body, st = c.detail(it)
                if body:
                    open(os.path.join(ct_dir, ten_j(it)), "w", encoding="utf-8").write(body)
                    try:  # ghi vài mẫu 'thông tin khác' vào nhật ký để dò thêm nhà cung cấp
                        jj = json.loads(body)
                        tk = {kk: vv for kk, vv in jj.items() if "ttkhac" in kk.lower() and vv}
                        if tk:
                            n_tk += 1
                            if n_tk <= 3:
                                print(f"  mẫu thông tin khác ({it.get('nbmst')} {it.get('khhdon')} số {it.get('shdon')}): "
                                      + json.dumps(tk, ensure_ascii=False)[:800])
                    except Exception:
                        pass
                elif st not in (429,):
                    open(os.path.join(ct_dir, ten_j(it)), "w", encoding="utf-8").write("{}")
                time.sleep(0.8)
            if can_ct:
                print(f"  {n_tk}/{len(can_ct)} HĐ có 'thông tin khác' (mã tra cứu) trong chi tiết trên cổng")
        bk = os.path.join(a.out, f"bang_ke_chi_tiet_{a.loai}.xlsx")
        tien_do(0.99, "Lập bảng kê hàng hóa")
        try:  # XML và cổng đều không có tên hàng (HĐ không mã) -> đọc từ PDF gốc đã ghép
            import doc_pdf
            kq["ct_moi"] += doc_pdf.bu(ds, xml_dir, ngay_vn, lambda i, n: (kiem_tra(), tien_do(0.99, f"Đọc tên hàng từ PDF {i}/{n}")))
        except (OSError, ValueError) as e:
            print(f"  không đọc được PDF gốc: {e}")
        if kq["xml_moi"] or kq["ct_moi"] or not os.path.exists(bk) or not thieu:
            tao_bang_ke(xml_dir, bk)
        else:
            print("Bảng kê: không có XML mới, giữ bảng kê cũ")
    in_tong_ket(kq, csv_path)
    return kq


def lay_chi_tiet(c, ds, xml_dir, ten_f, mst, bao, toi_da=300):
    """HĐ chưa có XML: lấy JSON chi tiết trên cổng, dựng XML riêng (thư mục chi_tiet_cong). Trả số HĐ mới."""
    import ct_cong
    ct_dir = os.path.join(xml_dir, "detail")
    os.makedirs(ct_dir, exist_ok=True)
    ten = lambda it: ten_f(it)[:-4]
    thieu = [it for it in ds if not os.path.exists(os.path.join(xml_dir, ten_f(it)))
             and not os.path.exists(os.path.join(xml_dir, ct_cong.THU_MUC, ten(it) + ".xml"))]
    moi, can = 0, []
    for it in thieu:
        p = os.path.join(ct_dir, ten(it) + ".json")
        try:
            if os.path.exists(p):
                j = json.load(open(p, encoding="utf-8"))
                if ct_cong.luu(j, xml_dir, ten(it), ngay_vn):  # đã lấy JSON từ lần trước
                    moi += 1
                    continue
                if time.time() - os.path.getmtime(p) < 7 * 86400:  # cổng không có chi tiết: 7 ngày mới thử lại
                    continue
        except Exception:
            pass
        can.append(it)
    chi_nhanh = lambda it: "-" in str(it.get("nmmst") or "")
    can.sort(key=lambda it: str(it.get("tdlap") or ""), reverse=True)
    can.sort(key=lambda it: not chi_nhanh(it))  # HĐ chi nhánh trước
    con, can = max(0, len(can) - toi_da), can[:toi_da]
    if can:
        print(f"Lấy chi tiết hàng hóa trên cổng cho {len(can)} HĐ không có XML ({sum(map(chi_nhanh, can))} HĐ của chi nhánh)"
              + (f" – còn {con} HĐ lấy ở lần tải sau" if con else ""))
    loi = {}
    for i, it in enumerate(can, 1):
        kiem_tra()
        bao(i, f"Lấy chi tiết hàng hóa {i}/{len(can)}")
        body, st = c.detail(it)
        ok = False
        try:
            if body:
                open(os.path.join(ct_dir, ten(it) + ".json"), "w", encoding="utf-8").write(body)
                j = json.loads(body)
                ok = ct_cong.luu(j, xml_dir, ten(it), ngay_vn)
                if not ok:
                    st = "không có dòng hàng (hdhhdvu)"
            elif st not in (0, 429):
                open(os.path.join(ct_dir, ten(it) + ".json"), "w", encoding="utf-8").write("{}")
        except Exception as e:
            st = type(e).__name__
        if ok:
            moi += 1
        else:
            loi.setdefault(str(st), []).append(ten(it))
        time.sleep(0.8)
    if moi:
        print(f"  đã có chi tiết hàng hóa cho {moi} HĐ không có XML")
    for st, x in loi.items():
        print(f"  không lấy được chi tiết {len(x)} HĐ – {st}: {', '.join(x[:5])}{' …' if len(x) > 5 else ''}")
    return moi


def in_tong_ket(kq, csv_path=""):
    ten = "MUA VÀO" if kq["loai"] == "mua" else "BÁN RA"
    print(f"\n----- TỔNG KẾT HÓA ĐƠN {ten} -----")
    print(f"  Có mã          : {kq['Có mã']}")
    print(f"  Không mã       : {kq['Không mã']}")
    print(f"  Máy tính tiền  : {kq['Máy tính tiền']}")
    print(f"  TỔNG CỘNG      : {kq['tong']} hóa đơn" + (f"  -> {csv_path}" if csv_path else ""))
    if kq["xml_moi"] or kq["xml_co_san"] or kq["xml_loi"]:
        print(f"  XML: tải mới {kq['xml_moi']}, đã có {kq['xml_co_san']}, lỗi {kq['xml_loi']}"
              + (" (chạy lại để tải tiếp)" if kq["xml_loi"] else ""))
    if kq["loi_tra"]:
        print(f"  ⚠ Chưa tra được: {', '.join(kq['loi_tra'])} – chạy lại để tải đủ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-u", "--user", required=True, help="MST đăng nhập")
    ap.add_argument("-p", "--password")
    ap.add_argument("--tu", required=True, help="dd/mm/yyyy")
    ap.add_argument("--den", required=True, help="dd/mm/yyyy")
    ap.add_argument("--loai", choices=["ban", "mua"], default="mua")
    ap.add_argument("--out", default="hoa_don")
    ap.add_argument("--khong-xml", action="store_true", help="chỉ xuất danh sách CSV")
    ap.add_argument("--hien", action="store_true", help="hiện cửa sổ trình duyệt")
    a = ap.parse_args()
    pwd = a.password or getpass.getpass("Mật khẩu: ")
    try:
        run(a, pwd)
    finally:
        close()


if __name__ == "__main__":
    main()
