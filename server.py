"""Ứng dụng HDMAX (giao diện web chạy trong cửa sổ riêng).
Chạy: python server.py"""
import builtins, platform, glob, io, json, logging, os, re, sys, threading, time, traceback, zipfile
from argparse import Namespace
import xml.etree.ElementTree as ET

from flask import Flask, jsonify, request, send_file, abort
import keyring

APP = "ThueDienTu"
VERSION = "2.2.4"
UPDATE_REPO = "micaetranquoc-netizen/thue-dien-tu"
FROZEN = getattr(sys, "frozen", False)
# HOME: nơi chứa mã/tài nguyên (web, captcha_map.json); DATA: nơi ghi dữ liệu người dùng
HOME = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOME)
if sys.platform == "win32":
    DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP)
else:
    DATA = os.path.join(os.path.expanduser("~"), ".thuedientu")
os.makedirs(DATA, exist_ok=True)
os.environ["THUEDIENTU_DATA"] = DATA
os.environ["THUEDIENTU_GUI"] = "1"
CFG = os.path.join(DATA, "tai_khoan.json")
PROFILES = os.path.join(DATA, "profiles")
DEFAULT_OUT = os.path.join(os.path.expanduser("~"), "Documents", "ThueDienTu")

# Ứng dụng không có cửa sổ console -> stdout/stderr có thể là None
if sys.stdout is None or sys.stderr is None:
    _f = open(os.path.join(DATA, "app.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _f
    sys.stderr = sys.stderr or _f


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


PORT = int(os.environ.get("THUEDIENTU_PORT", 0)) or _free_port()

app = Flask(__name__, static_folder=os.path.join(HOME, "web"), static_url_path="/static")
logging.getLogger("werkzeug").setLevel(logging.ERROR)


# ================= cấu hình / tài khoản =================
def load_cfg():
    if os.path.exists(CFG):
        return json.load(open(CFG, encoding="utf-8"))
    return {"accounts": [], "out": DEFAULT_OUT}


def save_cfg(c):
    json.dump(c, open(CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def set_pw(kind, user, pw):
    pw = (pw or "").strip()  # dán mật khẩu hay dính khoảng trắng/xuống dòng
    if pw:
        keyring.set_password(APP, f"{kind}:{user}", pw)


def get_pw(kind, user):
    try:
        return (keyring.get_password(APP, f"{kind}:{user}") or "").strip()
    except Exception:
        return ""


def out_dir():
    return load_cfg().get("out") or DEFAULT_OUT


@app.get("/")
def index():
    r = send_file(os.path.join(HOME, "web", "index.html"), max_age=0, conditional=False, etag=False, last_modified=None)
    r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return r


@app.after_request
def _khong_luu_dem(r):  # cửa sổ ứng dụng (WebView2) không được giữ giao diện cũ sau khi cập nhật
    r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    r.headers["Pragma"] = "no-cache"
    return r


@app.get("/api/config")
def api_config():
    c = load_cfg()
    accs = [{**a, "co_mk_hd": bool(get_pw("hd", a["mst"])),
             "co_mk_etax": bool(get_pw("etax", a.get("etax_user", ""))),
             "web": [{**w, "co_mk": bool(get_pw("web", _khoa_web(w)))} for w in a.get("web") or []],
             "co_mk_email": bool(a.get("email") and get_pw("email", a["email"]))} for a in c["accounts"]]
    return jsonify({"accounts": accs, "out": c.get("out") or DEFAULT_OUT, "version": VERSION})


def _khoa_web(w):
    return f"{w['url'].split('/')[2].lower()}|{w.get('user', '')}"


@app.post("/api/account/pw")
def api_account_pw():  # hiện mật khẩu đã lưu trong form Sửa (POST JSON: trang web lạ không gọi được)
    if (request.remote_addr not in ("127.0.0.1", "::1") or not request.is_json
            or request.host.split(":")[0] not in ("127.0.0.1", "localhost")):
        abort(403)
    mst = (request.json or {}).get("mst", "")
    a = next((x for x in load_cfg()["accounts"] if x["mst"] == mst), None)
    if not a:
        abort(404)
    return jsonify(hd=get_pw("hd", mst), etax=get_pw("etax", a.get("etax_user", "")),
                   email=get_pw("email", a["email"]) if a.get("email") else "",
                   web={w["url"]: get_pw("web", _khoa_web(w)) for w in a.get("web") or []})


@app.post("/api/account")
def api_account_save():
    d = request.json
    c = load_cfg()
    mst = d["mst"].strip()
    if not mst:
        abort(400)
    cu = next((a for a in c["accounts"] if a["mst"] == mst), None)
    if cu and not d.get("old_mst"):  # "Thêm" trùng MST đã có: ô để trống = giữ thông tin cũ, không ghi đè mất
        for k in ("ten", "etax_user", "email", "imap"):
            d[k] = (d.get(k) or "").strip() or cu.get(k) or ""
        if d.get("web") is not None:
            co = {(w.get("url") or "").strip() for w in d["web"]}
            d["web"] = [w for w in cu.get("web") or [] if w["url"] not in co] + d["web"]
    acc = {"mst": mst, "ten": d.get("ten", "").strip(),
           "etax_user": d.get("etax_user", "").strip() or f"{mst}-QL",
           "email": d.get("email", "").strip(), "imap": d.get("imap", "").strip()}
    if acc["email"]:
        set_pw("email", acc["email"], d.get("email_pw", ""))
    set_pw("hd", mst, d.get("hd_pw", ""))
    set_pw("etax", acc["etax_user"], d.get("etax_pw", ""))
    old = d.get("old_mst") or mst
    acc["web"] = next((a.get("web") or [] for a in c["accounts"] if a["mst"] == old), [])
    if "web" in d:  # trang hóa đơn nhà cung cấp gán cho MST này
        acc["web"] = []
        for w in d["web"]:
            w = {"url": (w.get("url") or "").strip(), "user": (w.get("user") or "").strip(), "pw": w.get("pw")}
            if w["url"] and not re.match(r"https?://", w["url"], re.I):
                w["url"] = "https://" + w["url"]
            if not w["url"] or w["url"] in [x["url"] for x in acc["web"]]:
                continue
            if not re.match(r"https?://[^/\s]+\.[^/\s]+(/\S*)?$", w["url"], re.I):
                return jsonify(error=f"Địa chỉ trang nhà cung cấp chưa đúng: {w['url']}"), 400
            set_pw("web", _khoa_web(w), w.pop("pw"))
            acc["web"].append(w)
    c["accounts"] = [a for a in c["accounts"] if a["mst"] != old]
    c["accounts"].append(acc)
    c["accounts"].sort(key=lambda a: a["mst"])
    save_cfg(c)
    return jsonify(ok=True)


@app.delete("/api/account/<mst>")
def api_account_del(mst):
    c = load_cfg()
    for a in [a for a in c["accounts"] if a["mst"] == mst]:
        for k, u in (("hd", a["mst"]), ("etax", a.get("etax_user", ""))):
            try:
                keyring.delete_password(APP, f"{k}:{u}")
            except Exception:
                pass
    c["accounts"] = [a for a in c["accounts"] if a["mst"] != mst]
    save_cfg(c)
    return jsonify(ok=True)


@app.post("/api/out")
def api_out():
    c = load_cfg()
    c["out"] = request.json["out"]
    save_cfg(c)
    return jsonify(ok=True)


def _mo(p):
    try:
        if sys.platform == "win32":
            os.startfile(p)
        elif sys.platform == "darwin":
            os.system(f'open "{p}"')
        else:
            os.system(f'xdg-open "{p}" >/dev/null 2>&1 &')
    except Exception as e:
        print("Không mở được:", e)


@app.post("/api/openurl")
def api_openurl():
    u = request.json.get("url", "")
    if not re.match(r"https?://", u):
        abort(400)
    import webbrowser
    webbrowser.open(u)
    return jsonify(ok=True)


@app.post("/api/openfile")
def api_openfile():
    p = os.path.abspath(request.json.get("path", ""))
    if not p.startswith(os.path.abspath(out_dir())) or not os.path.exists(p):
        abort(404)
    if request.json.get("folder"):
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(["explorer", "/select,", p])
        else:
            _mo(os.path.dirname(p))
    else:
        _mo(p)
    return jsonify(ok=True)


@app.post("/api/open")
def api_open():
    p = request.json.get("path") or out_dir()
    if not os.path.abspath(p).startswith(os.path.abspath(out_dir())):
        p = out_dir()
    os.makedirs(p, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(p)
    elif sys.platform == "darwin":
        os.system(f'open "{p}"')
    else:
        os.system(f'xdg-open "{p}"')
    return jsonify(ok=True)


@app.get("/api/file")
def api_file():
    p = os.path.abspath(request.args["path"])
    if not p.startswith(os.path.abspath(out_dir())) or not os.path.isfile(p):
        abort(404)
    return send_file(p, as_attachment=request.args.get("dl") == "1")


# ================= tiến trình tải (job) =================
class Job:
    def __init__(self):
        self.running = False
        self.log = []
        self.question = None
        self.answer = None
        self.status = ""
        self.tong = self.xong = 0  # số phần việc (MST × loại) cho thanh %
        self.lock = threading.Lock()

    def write(self, s):
        with self.lock:
            self.log.append(s)
        try:
            with open(os.path.join(DATA, "last_job.log"), "a", encoding="utf-8") as f:
                f.write(s)
        except Exception:
            pass

    def flush(self):
        pass

    def ask(self, prompt=""):
        self.answer = None
        self.question = prompt
        from dieu_khien import STOP, DungTai
        while self.answer is None:
            if STOP.is_set():
                self.question = None
                raise DungTai("Đã dừng theo yêu cầu")
            time.sleep(0.2)
        self.question = None
        return self.answer


JOB = Job()
_real_stdout = sys.stdout


@app.get("/api/job")
def api_job():
    since = int(request.args.get("since", 0))
    with JOB.lock:
        lines = JOB.log[since:]
        n = len(JOB.log)
    from dieu_khien import PROG
    tong = max(JOB.tong, 1)
    pct = 100.0 if not JOB.running and JOB.tong else min(99.9, 100.0 * (JOB.xong + PROG["sub"]) / tong)
    return jsonify(running=JOB.running, log="".join(lines), next=n, question=JOB.question, status=JOB.status,
                   pct=round(pct, 1), buoc=PROG["text"], loi=list(getattr(JOB, "loi", []))[:10])


@app.post("/api/job/stop")
def api_job_stop():
    from dieu_khien import STOP
    if JOB.running:
        STOP.set()
        JOB.status = "Đang dừng…"
        print("\n⏹ Đã nhận lệnh DỪNG – dừng ở bước kế tiếp, dữ liệu đã tải được giữ lại…", file=JOB)
    return jsonify(ok=True)


@app.post("/api/answer")
def api_answer():
    JOB.answer = request.json.get("text", "")
    return jsonify(ok=True)


@app.post("/api/job")
def api_job_start():
    if JOB.running:
        return jsonify(error="Đang có tiến trình chạy"), 409
    d = request.json
    JOB.running, JOB.log, JOB.status = True, [], "Bắt đầu"
    try:
        os.remove(os.path.join(DATA, "last_job.log"))
    except OSError:
        pass
    threading.Thread(target=worker, args=(d,), daemon=True).start()
    return jsonify(ok=True)


def worker(d):
    from dieu_khien import STOP, DungTai
    STOP.clear()
    sys.stdout = sys.stderr = JOB
    builtins.input = JOB.ask
    c = load_cfg()
    out = c.get("out") or DEFAULT_OUT
    accs = [a for a in c["accounts"] if a["mst"] in d["msts"]]
    jobs, tu, den = set(d["jobs"]), d["tu"], d["den"]
    loi, tong_hd = [], []
    JOB.loi = loi
    from dieu_khien import tien_do
    JOB.tong = len(accs) * (len(jobs & {"mua", "ban"}) + bool(jobs & {"tokhai", "gnt"}))
    JOB.xong = 0
    tien_do(0, "Bắt đầu")

    def xong_phan():
        JOB.xong += 1
        tien_do(0)
    try:
        for n, a in enumerate(accs, 1):
            mst = a["mst"]
            goc = os.path.join(out, mst)
            JOB.status = f"[{n}/{len(accs)}] {mst}"
            print(f"Phiên bản {VERSION} | {platform.platform()} | Từ {tu} đến {den} | {sorted(jobs)}")
            print(f"\n{'=' * 60}\n {mst}  {a.get('ten', '')}\n{'=' * 60}")
            if jobs & {"mua", "ban"}:
                import tai_hoa_don
                pw, da = get_pw("hd", mst), False
                if not pw:
                    loi.append(f"{mst}: chưa lưu mật khẩu hóa đơn")
                for loai in ("mua", "ban"):
                    if loai not in jobs:
                        continue
                    if not pw:
                        xong_phan()
                        continue
                    tien_do(0, f"{mst} – hóa đơn {'mua vào' if loai == 'mua' else 'bán ra'}")
                    print(f"\n>>> Hóa đơn {loai.upper()}")
                    try:
                        kq = tai_hoa_don.run(Namespace(user=mst, tu=tu, den=den, loai=loai, khong_xml=not d.get("xml", True),
                                                  out=os.path.join(goc, "hoa_don"), skip_login=da,
                                                  hien=d.get("hien", False), thieu=d.get("thieu", True)), pw)
                        da = True
                        if kq:
                            tong_hd.append((mst, kq))
                            if kq.get("loi_tra"):
                                loi.append(f"{mst} HĐ {loai}: chưa tra được {len(kq['loi_tra'])} kỳ "
                                           f"({', '.join(kq['loi_tra'][:4])}{'…' if len(kq['loi_tra']) > 4 else ''}) – bấm Bắt đầu tải lại để tải tiếp")
                    except DungTai:
                        raise
                    except Exception as e:
                        traceback.print_exc()
                        print(f"\n❌ LỖI hóa đơn {loai}: {e}")
                        loi.append(f"{mst} HĐ {loai}: {e}")
                    xong_phan()
                tai_hoa_don.close()
            if jobs & {"tokhai", "gnt"}:
                import tai_to_khai
                print("\n>>> Tờ khai + giấy nộp tiền: Tra cứu hồ sơ trên dichvucong.gdt.gov.vn (2 tab: DVC và Thuế điện tử)")
                try:
                    kt = tai_to_khai.run(Namespace(user=a["etax_user"], tu=tu, den=den, an=d.get("an", True), gnt="gnt" in jobs, tokhai="tokhai" in jobs,
                                              out=os.path.join(goc, "to_khai"),
                                              profile=os.path.join(DATA, "profiles_dvc", mst)),
                                    get_pw("etax", a["etax_user"]))
                    if kt and kt.get("loi_doan"):
                        loi.append(f"{mst} tờ khai/GNT: chưa tra được {len(kt['loi_doan'])} đoạn ngày "
                                   f"({', '.join(kt['loi_doan'][:3])}{'…' if len(kt['loi_doan']) > 3 else ''})")
                except DungTai:
                    raise
                except Exception as e:
                    traceback.print_exc()
                    print(f"\n❌ LỖI tờ khai: {e}")
                    loi.append(f"{mst} tờ khai: {e}")
                xong_phan()
        if tong_hd:
            print(f"\n{'=' * 60}\n TỔNG HÓA ĐƠN ĐÃ TẢI\n{'=' * 60}")
            for m, k in tong_hd:
                print(f" {m} {'Mua vào' if k['loai'] == 'mua' else 'Bán ra '}: {k['tong']:>5}  "
                      f"(có mã {k['Có mã']}, không mã {k['Không mã']}, máy tính tiền {k['Máy tính tiền']})")
            print(f" TỔNG CỘNG: {sum(k['tong'] for _, k in tong_hd)} hóa đơn")
        print("\n✔ HOÀN TẤT" + ("" if not loi else "\nLỗi:\n  " + "\n  ".join(loi)))
    except DungTai:
        da_dung = True
        try:
            import tai_hoa_don
            tai_hoa_don.close()
        except Exception:
            pass
        print("\n⏹ ĐÃ DỪNG TẢI. Dữ liệu đã tải được giữ nguyên; lần sau bấm Bắt đầu tải (bật 'Chỉ tải HĐ còn thiếu') để tải tiếp.")
    finally:
        JOB.status = "Đã dừng" if STOP.is_set() else "Xong" if not loi else f"Xong ({len(loi)} lỗi)"
        JOB.running = False
        sys.stdout = sys.stderr = _real_stdout


# ================= đọc dữ liệu đã tải =================
TTHAI = {1: "Hóa đơn mới", 2: "Thay thế", 3: "Điều chỉnh", 4: "Bị thay thế", 5: "Bị điều chỉnh", 6: "Đã hủy"}


TTXLY = {5: "Đã cấp mã", 6: "TCT nhận k mã", 8: "Máy tính tiền"}


def _note_path(mst):
    return os.path.join(out_dir(), mst, "hoa_don", "xu_ly.json")


def _notes(mst):
    p = _note_path(mst)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def _inv_key(x):
    return f"{x.get('nbmst')}|{x.get('khmshdon')}|{x.get('khhdon')}|{x.get('shdon')}"


# Tổ chức cung cấp giải pháp HĐĐT (MSTTCGP trong XML) -> tên, trang tra cứu chung (dùng khi XML không ghi link)
NCC = {"0100109106": ("Viettel", "https://vinvoice.viettel.vn/utilities/invoice-search"),
       "0100684378": ("VNPT", ""), "0101243150": ("MISA", "https://www.meinvoice.vn/tra-cuu"),
       "0101360697": ("BKAV", "https://van.ehoadon.vn/TCHD"), "0101248141": ("FPT", ""),
       "0105987432": ("SoftDreams (EasyInvoice)", ""), "0106713804": ("HiLo", "https://tracuuhddt78.hilo.com.vn"),
       "0100727825": ("FAST", "https://einvoice.fast.com.vn")}
_META = {}
_META_BAN = [False]  # có thay đổi chưa ghi đĩa


def _meta_file():
    return os.path.join(out_dir(), "_cache_meta.json")


def _meta_load():
    if _META:
        return
    try:
        for zp, (mt, m) in json.load(open(_meta_file(), encoding="utf-8")).items():
            _META[zp] = (mt, m)
    except Exception:
        pass
    _META.setdefault("__", (0, {}))


def _meta_save():
    if _META_BAN[0]:
        try:
            tmp = _meta_file() + ".tmp"
            json.dump({z: v for z, v in _META.items() if z != "__"}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
            os.replace(tmp, _meta_file())
            _META_BAN[0] = False
        except Exception:
            pass


def xml_meta(zp):
    """Từ file zip XML hóa đơn: giải nén XML gốc, lấy mã/link tra cứu và nhà cung cấp HĐĐT."""
    try:
        mt = os.path.getmtime(zp)
    except OSError:
        return {}
    _meta_load()
    if _META.get(zp, (None,))[0] == mt and _META[zp][1].get("_v") == 5:
        return _META[zp][1]
    _META_BAN[0] = True
    m = {}
    try:
        xs = _xml_texts(zp)
        n, data = max(xs, key=lambda t: (b"DLHDon" in t[1], len(t[1]))) if xs else (None, None)
        if data:
            out = os.path.join(os.path.dirname(zp), "xml", os.path.basename(zp)[:-4] + ".xml")
            if not os.path.exists(out):
                os.makedirs(os.path.dirname(out), exist_ok=True)
                open(out, "wb").write(data)
            m["xml"] = out
            r = _root(data)
            tc = _first(r, "MSTTCGP")
            ten, link_ncc = NCC.get(tc, ("", ""))
            m["ncc"] = ten or tc
            ma = link = ""
            for e in r.iter("TTin"):
                k = (_first(e, "TTruong") or "").lower()
                v = (_first(e, "DLieu") or "").strip()
                if not v:
                    continue
                if _la_link(k, v):
                    link = link or _la_link(k, v)
                elif MA_TC.search(k) and not ma and len(v) < 80:
                    ma = v
            if not link:
                for e in r.iter():
                    t = (e.text or "").strip()
                    if t.lower().startswith("http") and "w3.org" not in t and "xmldsig" not in t:
                        link = t
                        break
            m["tcgp"] = tc
            if not ma or not link:
                chu = " ".join((e.text or "") for e in r.iter() if e.tag not in ("SignatureValue", "X509Certificate", "DigestValue"))
                if not ma:
                    mm = re.search(r"(?:mã\s*tra\s*cứu|mã\s*(?:số\s*)?bí\s*mật|mã\s*bảo\s*mật|mã\s*nhận\s*hóa\s*đơn|search\s*code|invoice\s*code|secret\s*code)\s*[:：]?\s*([A-Za-z0-9_\-]{5,60})", chu, re.I)
                    ma = mm[1] if mm else ma
                if not link:
                    mm = re.search(r"tra\s*cứu[^:]{0,60}?(?:tại|website|web)\s*[:：]?\s*((?:https?://)?[a-z0-9][a-z0-9.\-]+\.[a-z]{2,}(?:/[^\s,;)]*)?)", chu, re.I)
                    if mm:
                        link = mm[1] if mm[1].lower().startswith("http") else "https://" + mm[1]
            if not link and tc == "0105987432":  # EasyInvoice: trang riêng của từng người bán
                link_ncc = f"http://{_first(r, 'MST')}hd.easyinvoice.vn"
            m.update(ma_tc=ma, link_tc=link or link_ncc, link_rieng=_rieng(link))
            items = list(r.iter("HHDVu"))
            if items:
                def ten(it):
                    return (_first(it, "THHDVu") or "").lower()
                ck = [it for it in items if _first(it, "TChat") == "3" or "chiết khấu" in ten(it) or "chiet khau" in ten(it)]
                km = [it for it in items if _first(it, "TChat") == "2"
                      or re.search(r"quà tặng|qua tang|hàng tặng|tặng kèm|khuyến mại|khuyến mãi|hàng km", ten(it))]
                if len(ck) == len(items):
                    m["loai_hd"] = "HĐ chiết khấu"
                elif len(km) == len(items):
                    m["loai_hd"] = "Quà tặng"
                elif ck:
                    m["loai_hd"] = "Có dòng chiết khấu"
                elif km:
                    m["loai_hd"] = "Có hàng quà tặng/KM"
            lq = r.find(".//TTHDLQuan")
            if lq is not None:  # thông tin hóa đơn bị thay thế / bị điều chỉnh
                m["lq_tc"] = _first(lq, "TCHDon")
                m["lq_kh"] = (_first(lq, "KHMSHDCLQuan") or "") + (_first(lq, "KHHDCLQuan") or "")
                m["lq_so"] = _first(lq, "SHDCLQuan") or ""
                m["lq_ngay"] = (_first(lq, "NLHDCLQuan") or "")[:10]
            # HĐ hỗ trợ / không thu tiền: tìm trong tên hàng, ghi chú, thông tin khác (bỏ phần chữ ký số)
            txt = " ".join((e.text or "") for e in r.iter() if e.tag.split("}")[-1] in
                           ("THHDVu", "DLieu", "GChu", "TTKhac", "HTTToan", "LDDNBo", "MTa", "TTDieuChinh")).lower()
            if re.search(r"không thu tiền|khong thu tien|không tính tiền|khong tinh tien|không thanh toán|khong thanh toan", txt):
                m["ht"] = "HĐ hỗ trợ – không thu tiền" if re.search(r"hỗ trợ|ho tro|tài trợ|tai tro", txt) else "Không thu tiền"
            elif re.search(r"hàng hỗ trợ|hang ho tro|hỗ trợ bán hàng|ho tro ban hang|hỗ trợ không|tài trợ|biếu tặng|bieu tang", txt):
                m["ht"] = "HĐ hỗ trợ"
            m["httt"] = _first(r, "HTTToan")
            nlap = _first(r, "NLap")
            if re.match(r"\d{4}-\d{2}-\d{2}", nlap or ""):
                m["nlap"] = nlap[:10]
            nm = r.find(".//NMua")
            if nm is not None:
                m["xml_ten_mua"] = _first(nm, "Ten") or _first(nm, "HVTNMHang")
                m["xml_mst_mua"] = _first(nm, "MST")
    except Exception:
        pass
    m["_v"] = 5
    _META[zp] = (mt, m)
    return m


MA_TC = re.compile(r"tra c[ứu]u|tracuu|matc|mã tc|ma tc|bảo mật|bao mat|bí mật|bi mat|mật mã|fkey|search|lookup|secret|mã nhận|transaction|reservation")


def _la_link(ten, v):
    """Link tra cứu, kể cả khi NCC chỉ ghi tên miền (vd PortalLink = tracuu.easyinvoice.vn)."""
    if v.lower().startswith("http"):
        return v
    if re.search(r"link|portal|website|url|trang|tra c[ứu]u|tracuu", ten) and re.fullmatch(r"([a-z0-9-]+\.)+[a-z]{2,}(/\S*)?", v, re.I) and "@" not in v:
        return "https://" + v
    return ""


def _rieng(link):
    """Link riêng của 1 hóa đơn (có đường dẫn/tham số), không phải trang chủ của NCC."""
    return bool(re.match(r"https?://[^/]+/.*[=\d]", link or "", re.I))


def _ma_tu_json(o):
    """Tìm mã tra cứu + link tra cứu trong JSON chi tiết HĐ (các mục ttruong/dlieu ở mọi cấp)."""
    ma = link = ""
    st = [o]
    while st:
        x = st.pop()
        if isinstance(x, dict):
            t = str(x.get("ttruong") or x.get("TTruong") or "").lower()
            v = str(x.get("dlieu") or x.get("DLieu") or "").strip()
            if t and v:
                if _la_link(t, v):
                    link = link or _la_link(t, v)
                elif MA_TC.search(t) and not ma and len(v) < 80:
                    ma = v
            st += list(x.values())
        elif isinstance(x, list):
            st += x
        elif isinstance(x, str) and not link and re.match(r"https?://", x) and "gdt.gov.vn" not in x and len(x) < 200:
            link = x
    return ma, link


_CT = {}


def _detail_meta(p):
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {}
    if _CT.get(p, (None,))[0] == mt:
        return _CT[p][1]
    m = {}
    try:
        ma, link = _ma_tu_json(json.load(open(p, encoding="utf-8")))
        if ma:
            m["ma_tc"] = ma
        if link:
            m["link_tc"], m["link_rieng"] = link, False
    except Exception:
        pass
    _CT[p] = (mt, m)
    return m


def _ngay_vn(s):
    from tai_hoa_don import ngay_vn
    return ngay_vn(s)


def _pdf_of(zp):
    return os.path.join(os.path.dirname(zp), "pdf", re.sub(r"\.(zip|xml)$", "", os.path.basename(zp), flags=re.I) + ".pdf")


def _trong_out(p):
    p = os.path.abspath(p)
    if not p.startswith(os.path.abspath(out_dir())) or not os.path.isfile(p):
        abort(404)
    return p


@app.get("/api/inv/view")
def api_inv_view():
    import hd_view
    p = _trong_out(request.args["path"])
    try:
        return hd_view.html_hd(p)
    except Exception as e:
        return f"<p>Không đọc được XML: {e}</p>", 500


@app.post("/api/inv/pdf")
def api_inv_pdf():
    import hd_view
    ps = [_trong_out(p) for p in request.json.get("paths", [])]
    nhom = {}
    for p in ps:
        nhom.setdefault(os.path.join(os.path.dirname(p), "pdf"), []).append(p)
    kq = []
    for d, ds in nhom.items():
        kq += hd_view.tao_pdf(ds, d)
    ok = [x[1] for x in kq if x[1]]
    if request.json.get("open") and len(ok) == 1:
        _mo(ok[0])
    elif request.json.get("open") and ok:
        _mo(os.path.dirname(ok[0]))
    return jsonify(ok=len(ok), loi=[f"{os.path.basename(a)}: {c}" for a, b, c in kq if not b])


def _ten_hd(r):
    return f"{r.get('mst_ban') or ''}_{r.get('ky_hieu') or ''}_{r.get('so') or ''}"


def _goc_path(mst, loai, r):
    return os.path.join(out_dir(), mst, "hoa_don", f"xml_{loai}", "pdf_goc", _ten_hd(r) + ".pdf")


def bu_hang_pdf(mst, loais=("mua", "ban")):
    """HĐ mà XML/cổng thuế không có tên hàng: đọc từ PDF gốc vừa ghép, rồi lập lại bảng kê."""
    import doc_pdf
    from bang_ke import tao_bang_ke
    from dieu_khien import tien_do, kiem_tra
    n = 0
    for lo in loais:
        goc = os.path.join(out_dir(), mst, "hoa_don")
        p, xd = os.path.join(goc, f"danh_sach_{lo}.json"), os.path.join(goc, f"xml_{lo}")
        if not os.path.exists(p):
            continue
        moi = doc_pdf.bu(json.load(open(p, encoding="utf-8")), xd, _ngay_vn,
                         lambda i, t: (kiem_tra(), tien_do(0.99, f"Đọc tên hàng từ PDF {i}/{t}")))
        if moi:
            n += moi
            try:
                tao_bang_ke(xd, os.path.join(goc, f"bang_ke_chi_tiet_{lo}.xlsx"))
            except OSError as e:
                print(f"  chưa cập nhật được file bảng kê (đang mở Excel?): {e}")
    return n


def nhap_goc(d):
    """Lấy PDF/XML gốc: tải đính kèm email (nếu đã cài) + đọc thư mục thả PDF, ghép với HĐ đã tải."""
    import nhap_pdf
    import shutil
    from dieu_khien import tien_do, kiem_tra, STOP
    STOP.clear()
    sys.stdout = sys.stderr = JOB
    mst = d["mst"]
    acc = next((a for a in load_cfg()["accounts"] if a["mst"] == mst), {})
    nhan = os.path.join(out_dir(), mst, "HD_goc_nhan")  # thư mục thả PDF (bạn chép vào đây)
    mail_dir = os.path.join(out_dir(), mst, "HD_goc_nhan", "_email")
    os.makedirs(nhan, exist_ok=True)
    dem = {"goc": 0, "xml": 0, "da_co": 0, "khong_khop": 0}
    try:
        chon = [w for w in acc.get("web") or [] if w["url"] in (d.get("web") or [])]
        if chon:
            import web_ncc
            co = {((r.get("ky_hieu") or "")[-6:], str(r.get("so") or "").lstrip("0"))
                  for lo in ("mua", "ban") for r in invoices(mst, lo) if r.get("pdf_goc")}
            if os.path.isdir(os.path.join(nhan, "_web")):  # file đã tải ở lần bị dừng giữa chừng
                for f in os.listdir(os.path.join(nhan, "_web")):
                    m = re.search(r"([CK]\d\d[A-Z][A-Z0-9]{2})_0*(\d+)(?!\d)", f, re.I)
                    if m and f.lower().endswith(".pdf"):
                        co.add((m[1].upper(), m[2]))

            def da_co(chu):
                so = {x.lstrip("0") for x in re.findall(r"(?<![\d.,/])\d+(?![\d.,/])", chu)}
                return any(kh in chu and s in so for kh, s in co if kh and s)
        for w in chon:
            print(f"Mở trang nhà cung cấp: {w['url']}\n  (trên cửa sổ Edge: mở danh sách hóa đơn, bấm “Tải tất cả” ở góc phải dưới; xong bấm “Xong” hoặc đóng Edge)")
            tien_do(0.0, "Đã mở trang nhà cung cấp – chờ bạn thao tác trên cửa sổ Edge")
            try:
                n = web_ncc.PhienWeb(os.path.join(DATA, "profiles_web", re.sub(r"\W", "_", mst)), os.path.join(nhan, "_web"), da_co,
                                     tk=w.get("user", ""), mk=get_pw("web", _khoa_web(w)),
                                     hoc_file=os.path.join(DATA, "web_hoc.json")).chay_phien(w["url"])
                print(f"  Lấy được {n} file mới từ trang này")
            except Exception as e:
                print(f"❌ {w['url']}: {e}")
                JOB.loi.append(f"{mst} trang NCC: {e}")
            if STOP.is_set():  # bấm Dừng khi đang mở trang = thôi tải, vẫn ghép file đã lấy
                STOP.clear()
                break
        if d.get("email") and acc.get("email"):
            pw = get_pw("email", acc["email"])
            if not pw:
                print("⚠ Chưa lưu mật khẩu ứng dụng email – vào Quản lý MST để nhập")
            else:
                host = acc.get("imap") or nhap_pdf.imap_host(acc["email"])
                print(f"Đọc email {acc['email']} ({host}), {d.get('ngay', 60)} ngày gần đây…")
                tien_do(0.05, "Đọc email")
                try:
                    n = nhap_pdf.lay_email(host, acc["email"], pw, mail_dir, int(d.get("ngay", 60)))
                    print(f"  tải {n} file đính kèm mới")
                except Exception as e:
                    print(f"❌ Không đọc được email: {e}")
                    JOB.loi.append(f"{mst} email: {e}")
        thu = [nhan] + ([d["thu_muc"]] if d.get("thu_muc") and os.path.isdir(d["thu_muc"]) else [])
        for t in thu + [x for x in (mail_dir, os.path.join(nhan, "_web")) if os.path.isdir(x)]:
            nhap_pdf.giai_zip(t)
        rows = {lo: invoices(mst, lo) for lo in ("mua", "ban")}
        tat = [(lo, r) for lo in rows for r in rows[lo]]
        idx_p = os.path.join(nhan, "_da_doc.json")
        try:
            idx = json.load(open(idx_p, encoding="utf-8"))
        except Exception:
            idx = {}
        files = []
        for t in thu:
            for dp, _, fs in os.walk(t):
                files += [os.path.join(dp, f) for f in fs if re.search(r"\.(pdf|xml)$", f, re.I)]
        print(f"Đọc {len(files)} file PDF/XML trong: {', '.join(thu)}")
        for i, f in enumerate(files, 1):
            kiem_tra()
            tien_do(0.1 + 0.9 * i / max(len(files), 1), f"Ghép file {i}/{len(files)}")
            khoa = f"{f}|{os.path.getmtime(f)}"
            if idx.get(khoa) == "ok":
                dem["da_co"] += 1
                continue
            if f.lower().endswith(".xml"):  # XML gốc người bán gửi -> bù cho HĐ cổng thuế không có XML (HĐ không mã…)
                try:
                    r0 = _root(open(f, "rb").read())
                    mb, kh, so = _first(r0, "MST"), _first(r0, "KHMSHDon") + _first(r0, "KHHDon"), _first(r0, "SHDon").lstrip("0")
                    hit = next(((lo, r) for lo, r in tat if r.get("mst_ban") == mb and r.get("ky_hieu") == kh
                                and str(r.get("so")).lstrip("0") == so), None)
                    if hit:
                        lo, r = hit
                        z = os.path.join(out_dir(), mst, "hoa_don", f"xml_{lo}", _ten_hd(r) + ".zip")
                        if not os.path.exists(z):
                            os.makedirs(os.path.dirname(z), exist_ok=True)
                            with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zz:
                                zz.write(f, os.path.basename(f))
                            dem["xml"] += 1
                            print(f"  + XML {os.path.basename(f)} -> HĐ {r['ky_hieu']} số {r['so']}")
                        idx[khoa] = "ok"
                    else:
                        idx[khoa] = "khong"
                except Exception:
                    idx[khoa] = "loi"
                continue
            hit = None
            for lo in rows:
                r, diem = nhap_pdf.ghep(f, rows[lo])
                if r:
                    hit = (lo, r)
                    break
            if not hit:
                dem["khong_khop"] += 1
                idx[khoa] = "khong"
                continue
            lo, r = hit
            g = _goc_path(mst, lo, r)
            os.makedirs(os.path.dirname(g), exist_ok=True)
            shutil.copy2(f, g)
            idx[khoa] = "ok"
            dem["goc"] += 1
            print(f"  + PDF gốc {os.path.basename(f)} -> HĐ {'mua' if lo == 'mua' else 'bán'} {r['ky_hieu']} số {r['so']}")
        json.dump(idx, open(idx_p, "w", encoding="utf-8"), ensure_ascii=False)
        n_hang = bu_hang_pdf(mst)
        JOB.status = (f"Ghép xong: {dem['goc']} PDF gốc, {dem['xml']} XML bù" + (f", {n_hang} HĐ lấy tên hàng từ PDF" if n_hang else "")
                      + (f", {dem['khong_khop']} file không khớp HĐ nào" if dem["khong_khop"] else ""))
        print(JOB.status)
    except Exception as e:
        JOB.status = f"Dừng/lỗi: {e}"
        print(JOB.status)
    finally:
        sys.stdout, sys.stderr = _real_stdout, sys.__stderr__
        JOB.running = False


@app.post("/api/inv/nhap")
def api_inv_nhap():
    if JOB.running:
        return jsonify(error="Đang có tiến trình chạy – chờ xong rồi làm"), 409
    JOB.running, JOB.log, JOB.status = True, [], "Lấy HĐ gốc"
    JOB.loi, JOB.tong, JOB.xong = [], 1, 0
    threading.Thread(target=nhap_goc, args=(request.json,), daemon=True).start()
    return jsonify(ok=True)


@app.post("/api/chon_thu_muc")
def api_chon_thu_muc():
    try:
        import webview
        w = webview.windows[0]
        r = w.create_file_dialog(webview.FOLDER_DIALOG)
        return jsonify(path=(r[0] if r else ""))
    except Exception as e:
        return jsonify(path="", loi=str(e))


def xuat_hang_loat(d):
    """Lưu XML / PDF của các HĐ đã chọn vào thư mục theo tháng: <MST>/Xuat_hoa_don/<Mua vao|Ban ra>/<yyyy-mm>/XML|PDF."""
    import shutil
    from dieu_khien import tien_do, kiem_tra, STOP
    STOP.clear()
    sys.stdout = sys.stderr = JOB
    mst, loai = d["mst"], d.get("loai", "mua")
    keys = set(d.get("keys") or [])
    rows = [r for r in invoices(mst, loai) if r.get("key") in keys]
    goc_dir = os.path.join(out_dir(), mst, "Xuat_hoa_don", "Mua vao" if loai == "mua" else "Ban ra")
    dem = {"xml": 0, "pdf_goc": 0, "pdf_dung": 0, "thieu_xml": 0, "loi": 0}
    bo = None
    ten = lambda r, ext: re.sub(r'[\\/:*?"<>|]', "_", f"{r.get('ngay', '')}_{r.get('ky_hieu', '')}_{r.get('so', '')}_"
                                f"{r.get('mst_ban') if loai == 'mua' else (r.get('mst_mua') or 'NTD')}") + ext
    try:
        print(f"Xuất {len(rows)} hóa đơn {'mua vào' if loai == 'mua' else 'bán ra'} theo tháng -> {goc_dir}")
        can_dung, bo = [], None
        if d.get("pdf") and d.get("goc"):
            import pdf_goc
            hoi = None
            if d.get("hoi"):
                hoi = lambda b64: JOB.ask(f'CAPTCHA_SVG:<img src="data:image/png;base64,{b64}" style="height:60px">')
            bo = pdf_goc.LayPdfGoc(DATA, hien=bool(d.get("hien")), hoi_captcha=hoi)
            ly_do = {}
        for i, r in enumerate(rows, 1):
            kiem_tra()
            tien_do(0.8 * i / max(len(rows), 1), f"Xuất hóa đơn {i}/{len(rows)}")
            thang = os.path.join(goc_dir, (r.get("ngay") or "khong-ngay")[:7])
            f = r.get("file") or ""
            if not f or not os.path.exists(f):
                dem["thieu_xml"] += 1
            if d.get("xml") and f and os.path.exists(f):
                os.makedirs(os.path.join(thang, "XML"), exist_ok=True)
                x = r.get("xml")
                if x and os.path.exists(x):
                    shutil.copy2(x, os.path.join(thang, "XML", ten(r, ".xml")))
                else:
                    shutil.copy2(f, os.path.join(thang, "XML", ten(r, ".zip")))
                dem["xml"] += 1
            if d.get("pdf"):
                dich = os.path.join(thang, "PDF", ten(r, "_HD-GOC.pdf"))
                dung = os.path.join(thang, "PDF", ten(r, "_BAN-DUNG.pdf"))
                if os.path.exists(dich):
                    continue
                data = None
                cache = _goc_path(mst, loai, r)
                if os.path.exists(cache):
                    data = open(cache, "rb").read()
                elif bo:
                    if True:
                        data, ly = bo.lay(r)
                        if data:
                            os.makedirs(os.path.dirname(cache), exist_ok=True)
                            open(cache, "wb").write(data)
                        nh = r.get("ncc") or "?"
                        ly_do.setdefault(nh, {}).setdefault("✔ " + ly if data else ly, 0)
                        ly_do[nh]["✔ " + ly if data else ly] += 1
                if data:
                    os.makedirs(os.path.dirname(dich), exist_ok=True)
                    open(dich, "wb").write(data)
                    if os.path.exists(dung):
                        os.remove(dung)  # đã có bản gốc -> bỏ bản dựng cũ
                    dem["pdf_goc"] += 1
                elif (f or r.get("ct")) and not os.path.exists(dung):
                    can_dung.append((r, f or r["ct"], dung))
        if bo:
            bo.dong()
            print("PDF gốc theo nhà cung cấp:")
            for nh, x in ly_do.items():
                print(f"  {nh}: " + "; ".join(f"{a} ×{b}" for a, b in x.items()))
        if dem["pdf_goc"]:
            bu_hang_pdf(mst, (loai,))
        if can_dung:
            import hd_view
            print(f"Dựng PDF từ XML cho {len(can_dung)} HĐ (không lấy được bản gốc từ nhà cung cấp)...")
            for j in range(0, len(can_dung), 50):
                kiem_tra()
                lo = can_dung[j:j + 50]
                tien_do(0.8 + 0.2 * j / len(can_dung), f"Dựng PDF {j}/{len(can_dung)}")
                kq = hd_view.tao_pdf([f for _, f, _ in lo], lambda f: os.path.join(os.path.dirname(f), "pdf"))
                for (r, f, dich), (_, pdf, loi) in zip(lo, kq):
                    if pdf and os.path.exists(pdf):
                        os.makedirs(os.path.dirname(dich), exist_ok=True)
                        shutil.copy2(pdf, dich)
                        dem["pdf_dung"] += 1
                    else:
                        dem["loi"] += 1
                        print(f"  lỗi PDF {os.path.basename(f)}: {loi}")
        tien_do(1, "Xong")
        JOB.status = (f"Xuất xong: {dem['xml']} XML, {dem['pdf_goc']} PDF gốc, {dem['pdf_dung']} PDF dựng từ XML"
                      + (f", {dem['thieu_xml']} HĐ chưa có XML" if dem["thieu_xml"] else "")
                      + (f", {dem['loi']} lỗi" if dem["loi"] else ""))
        print(JOB.status)
        if os.path.isdir(goc_dir):
            _mo(goc_dir)
    except Exception as e:
        JOB.status = f"Dừng/lỗi: {e}"
        print(JOB.status)
    finally:
        try:
            bo and bo.dong()
        except Exception:
            pass
        sys.stdout, sys.stderr = _real_stdout, sys.__stderr__
        JOB.running = False


@app.post("/api/inv/xuat")
def api_inv_xuat():
    if JOB.running:
        return jsonify(error="Đang có tiến trình chạy – chờ xong rồi xuất"), 409
    JOB.running, JOB.log, JOB.status = True, [], "Xuất hóa đơn hàng loạt"
    JOB.loi, JOB.tong, JOB.xong = [], 1, 0
    threading.Thread(target=xuat_hang_loat, args=(request.json,), daemon=True).start()
    return jsonify(ok=True)


def _lien_quan(r, x):
    """HĐ thay thế / điều chỉnh: ghi HĐ gốc, đánh dấu khác kỳ (tháng HĐ gốc ≠ tháng HĐ này)."""
    tc = str(r.get("lq_tc") or "")
    tt = x.get("tthai")
    loai = "tt" if tc == "1" or tt == 2 else "dc" if tc == "2" or tt == 3 else ""
    if not loai:
        return
    kh = r.get("lq_kh") or f"{x.get('khmshdgoc') or ''}{x.get('khhdgoc') or ''}"
    so = r.get("lq_so") or str(x.get("shdgoc") or "")
    ng = r.get("lq_ngay") or r.get("ngay_goc") or ""
    r["ngay_goc"] = ng
    ten = "Thay thế" if loai == "tt" else "Điều chỉnh"
    r["lq_loai"] = ten
    r["hd_goc"] = " ".join(t for t in (kh, ("số " + so) if so else "", ("ngày " + "/".join(ng[:10].split("-")[::-1])) if ng else "") if t)
    khac = bool(ng) and ng[:7] != (r.get("ngay") or "")[:7]
    r["khac_ky"] = khac
    if khac:
        r["mau"] = loai
    r["lq_note"] = f"{ten} HĐ {r['hd_goc']}".strip() + (f" – KHÁC KỲ (gốc T{ng[5:7]}/{ng[:4]})" if khac else "")


_INV = {}


def _mt(*ps):
    t = []
    for p in ps:
        try:
            t.append(os.path.getmtime(p))
        except OSError:
            t.append(0)
    return tuple(t)


def invoices(mst, loai):
    p = os.path.join(out_dir(), mst, "hoa_don", f"danh_sach_{loai}.json")
    if not os.path.exists(p):
        return []
    d = os.path.join(out_dir(), mst, "hoa_don", f"xml_{loai}")
    khoa = (mst, loai, out_dir())
    dau = _mt(p, _note_path(mst), d, os.path.join(d, "pdf"), os.path.join(d, "pdf_goc"), os.path.join(d, "detail"), os.path.join(d, "chi_tiet_cong"), os.path.join(d, "chi_tiet_pdf"))  # đổi file/ghi chú/thư mục -> đọc lại
    if _INV.get(khoa, (None,))[0] == dau:
        return _INV[khoa][1]
    rows = _invoices(mst, loai, p)
    _meta_save()
    _INV[khoa] = (dau, rows)
    return rows


def _invoices(mst, loai, p):
    xml_dir = os.path.join(out_dir(), mst, "hoa_don", f"xml_{loai}")
    notes = _notes(mst)
    rows = []
    for x in json.load(open(p, encoding="utf-8")):
        f = os.path.join(xml_dir, f"{x.get('nbmst')}_{x.get('khmshdon')}{x.get('khhdon')}_{x.get('shdon')}.zip")
        k = _inv_key(x)
        n = notes.get(k, {})
        goc = _ngay_vn(x.get("tdlhdgoc") or x.get("tdlhdon_goc") or "")
        rows.append({
            "key": k, "ky_hieu": f"{x.get('khmshdon', '')}{x.get('khhdon', '')}", "so": str(x.get("shdon") or ""),
            "ngay": _ngay_vn(x.get("tdlap")), "ngay_goc": goc,
            "mst_ban": x.get("nbmst"), "ten_ban": x.get("nbten"),
            "mst_mua": x.get("nmmst"), "ten_mua": x.get("nmten") or x.get("nmtnmua"),
            "chua_thue": x.get("tgtcthue"), "thue": x.get("tgtthue"),
            "ck": x.get("ttcktmai") or x.get("tgtcktmai") or 0, "phi": x.get("tgtphi") or 0,
            "tong": x.get("tgtttbso"),
            "trang_thai": TTHAI.get(x.get("tthai"), x.get("tthai")),
            "kq": x.get("nhom") or TTXLY.get(x.get("ttxly"), x.get("ttxly") or ""),
            "duyet": n.get("duyet", "Chưa duyệt"), "dv": bool(n.get("dv")), "ghi_chu": n.get("ghi_chu", ""),
            "file": f if os.path.exists(f) else "",
            **({k: v for k, v in xml_meta(f).items()} if os.path.exists(f) else {}),
            "pdf": _pdf_of(f) if os.path.exists(_pdf_of(f)) else ""})
        dm = _detail_meta(os.path.join(xml_dir, "detail", f"{x.get('nbmst')}_{x.get('khmshdon')}{x.get('khhdon')}_{x.get('shdon')}.json"))
        for kk, vv in dm.items():
            if not rows[-1].get(kk):
                rows[-1][kk] = vv
        g = os.path.join(xml_dir, "pdf_goc", f"{x.get('nbmst')}_{x.get('khmshdon')}{x.get('khhdon')}_{x.get('shdon')}.pdf")
        if os.path.exists(g):
            rows[-1]["pdf_goc"] = g
        r = rows[-1]
        if not r["file"]:  # cổng không cho xuất XML -> dùng chi tiết lấy từ màn hình Xem hóa đơn
            ct = next((c for c in (os.path.join(xml_dir, t, os.path.basename(f)[:-4] + ".xml") for t in ("chi_tiet_pdf", "chi_tiet_cong"))
                       if os.path.exists(c)), "")
            if ct:
                r["ct"], r["ct_pdf"] = ct, "chi_tiet_pdf" in ct
                r["pdf"] = _pdf_of(ct) if os.path.exists(_pdf_of(ct)) else ""
        lh = r.get("loai_hd", "")
        if lh == "HĐ chiết khấu":  # hóa đơn chiết khấu -> giá trị âm
            for k in ("chua_thue", "thue", "tong"):
                if isinstance(r[k], (int, float)):
                    r[k] = -abs(r[k])
        if r.get("nlap"):  # ngày lập ghi trên XML hóa đơn là chuẩn
            r["ngay"] = r["nlap"]
        _lien_quan(r, x)
        ht = r.get("ht") or ("Không thu tiền (T.Toán = 0)" if r.get("tong") == 0 and r.get("file") else "")
        auto = "; ".join(t for t in (r.get("lq_note"), lh, ht) if t)
        if auto and "ghi_chu" not in n:
            r["ghi_chu"] = auto
        if not r["ten_mua"]:
            r["ten_mua"] = r.get("xml_ten_mua") or ("Bán cho người tiêu dùng" if loai == "ban" else "")
        if not r["mst_mua"]:
            r["mst_mua"] = r.get("xml_mst_mua") or ""
    rows.sort(key=lambda r: r["ngay"])
    return rows


@app.post("/api/note")
def api_note():
    d = request.json
    notes = _notes(d["mst"])
    for k in d["keys"]:
        notes.setdefault(k, {}).update({kk: d[kk] for kk in ("duyet", "dv", "ghi_chu") if kk in d})
    os.makedirs(os.path.dirname(_note_path(d["mst"])), exist_ok=True)
    json.dump(notes, open(_note_path(d["mst"]), "w", encoding="utf-8"), ensure_ascii=False)
    return jsonify(ok=True)


CT = ["22", "23", "24", "25", "34", "35", "37", "38", "40", "43"]


def _xml_texts(path):
    """Trả về list (tên, bytes) các XML trong file .xml hoặc .zip."""
    try:
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return [(n, z.read(n)) for n in z.namelist() if n.lower().endswith(".xml")]
        if path.lower().endswith(".xml"):
            return [(path, open(path, "rb").read())]
    except Exception:
        pass
    return []


def _root(data):
    r = ET.fromstring(data)
    for e in r.iter():
        if isinstance(e.tag, str):
            e.tag = e.tag.split("}", 1)[-1]
    return r


def _first(r, *names):
    for n in names:
        for e in r.iter(n):
            if e.text and e.text.strip():
                return e.text.strip()
    return ""


def _num(s):
    t = str(s).strip().replace(" ", "")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", t):  # kiểu VN: 1.970.144.278 hoặc 1.234,5
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t.replace(",", ""))
    except (TypeError, ValueError):
        return None


def _la_gnt(tk, ten):
    """Giấy nộp tiền / chứng từ nộp NSNN. Tờ khai, hồ sơ đăng ký… không phải (dù tên TTHC có chữ 'người nộp thuế')."""
    t = (tk or "").lower()
    if re.search(r"tờ khai|to khai|\btk\b|đăng ký|dang ky|báo cáo|bao cao|quyết toán|thông báo|\d{2}/(gtgt|tndn|tncn|bvmt|ttđb)|ĐK-", t, re.I):
        return False
    g = r"giấy nộp tiền|giay nop tien|\bgnt\b|chứng từ nộp|chung tu nop|nộp tiền vào (nsnn|ngân sách)|c1-0[1-9]|nộp nsnn"
    return bool(re.search(g, t) or (not t and re.search(g, ten or "")))


def ho_so(mst):
    """Danh sách hồ sơ tra cứu trên dichvucong (2 tab DVC / thuế điện tử)."""
    jp = os.path.join(out_dir(), mst, "to_khai", "tokhai", "ds_ho_so.json")
    if not os.path.exists(jp):
        return []

    def col(r, *keys):
        for want in keys:
            for k in r:
                if not k.startswith("_") and want.lower() in k.lower() and r[k]:
                    return r[k]
        return ""
    out = []
    for r in json.load(open(jp, encoding="utf-8")):
        raw = [x for x in (r.get("_raw") or []) if x]
        ngay = col(r, "Ngày nộp", "Ngày gửi", "Thời gian nộp", "Ngày")
        ma = col(r, "Mã hồ sơ", "Mã giao dịch", "Số hồ sơ")
        tk = col(r, "Tờ khai", "Tên hồ sơ") or col(r, "Tên TTHC", "Thủ tục")
        ky = col(r, "Kỳ")
        if raw:  # tiêu đề cột không khớp -> đoán theo nội dung ô
            ngay = ngay or next((x for x in raw if re.search(r"\d{2}/\d{2}/\d{4}", x)), "")
            ma = ma or next((x for x in raw if re.fullmatch(r"[\w-]{10,}", x) and re.search(r"\d{6}", x)), "")
            ky = ky or next((x for x in raw if re.fullmatch(r"(Q\w*\s*)?\d{1,2}/\d{4}|\d{4}", x)), "")
            tk = tk or max((x for x in raw if re.search(r"[A-Za-zÀ-ỹ]{3}", x) and x not in (ngay, ma)), key=len, default="")
        m = re.search(r"(\d{2})/(\d{2})/(\d{4})", ngay or "")
        ten = f"{tk} {col(r, 'Tên TTHC')}".lower()
        f = (r.get("_files") or [""])[0]
        out.append({"to_khai": tk, "ky": ky, "loai": col(r, "Loại"), "lan": col(r, "Lần"), "ma_ho_so": ma,
                    "trang_thai": col(r, "Trạng thái", "Tình trạng"), "nguon": r.get("_nguon", ""),
                    "ngay_lap": f"{m[3]}-{m[2]}-{m[1]}" if m else ngay, "ngay_nop": ngay,
                    "file": f, "ten_file": os.path.basename(f), "files": r.get("_files") or [],
                    "la_gnt": _la_gnt(tk, ten),
                    "chi_tiet": " | ".join(raw)})
    return out


def _doc_to_khai(f):
    """Đọc thông tin + chỉ tiêu chính từ file tờ khai XML (hoặc zip chứa XML)."""
    for _, data in _xml_texts(f):
        try:
            r = _root(data)
        except Exception:
            continue
        ma, ten = _first(r, "maTKhai"), _first(r, "tenTKhai")
        if not (ma or ten):
            continue
        loai = _first(r, "loaiTKhai")
        row = {"to_khai": f"{_first(r, 'mauTKhai') or ma} - {ten}".strip(" -"),
               "ky": _first(r, "kyKKhai"), "kieu_ky": _first(r, "kieuKy"),
               "loai": {"C": "Chính thức", "B": "Bổ sung"}.get(loai, loai),
               "lan": _first(r, "soLan"), "ngay_lap": _first(r, "ngayLapTKhai", "ngayKy"), "xml": f}
        for c in CT:
            row[f"ct{c}"] = _num(_first(r, f"ct{c}"))
        return row
    return None


def to_khai(mst):
    d = os.path.join(out_dir(), mst, "to_khai", "tokhai")
    rows, dung = [], set()
    for h in ho_so(mst):
        if h["la_gnt"]:
            continue
        for f in h["files"]:
            x = _doc_to_khai(f) if os.path.isfile(f) else None
            if x:
                h.update({k: v for k, v in x.items() if v not in (None, "") and (k != "ngay_lap" or not h["ngay_lap"])})
                h["file"], h["ten_file"] = f, os.path.basename(f)
                break
        dung.update(os.path.abspath(f) for f in h["files"])
        rows.append(h)
    for f in sorted(glob.glob(os.path.join(d, "*"))):  # file tờ khai lẻ (không gắn hồ sơ)
        if f.endswith(".json") or os.path.abspath(f) in dung:
            continue
        x = _doc_to_khai(f)
        rows.append({"file": f, "ten_file": os.path.basename(f), "nguon": "File", **(x or {"to_khai": os.path.basename(f)})})
    rows.sort(key=lambda r: r.get("ngay_lap") or "", reverse=True)
    return rows


_GNT_TAG = {  # tên thẻ XML GNT (bỏ "_", chữ thường) -> cột
    "so_ct": ("sognt", "sogiaynoptien", "soctu", "sochungtu"),
    "ngay_lap": ("ngaylap", "ngaylapgnt", "nlap", "ngaygnt", "ngaylapct"),
    "ngay_nop": ("ngaynopthue", "ngaynop", "ngaynopgnt", "ngayctu", "ngaychungtu", "ngaynhantien"),
    "noi_dung": ("noidung", "noidungkt", "ndkt", "ndung", "tenndkt", "noidungnop", "tentmuc", "tentieumuc"),
    "tieu_muc": ("matmuc", "tieumuc", "matieumuc", "mandkt", "tmuc"),
    "ky_thue": ("kythue", "kyt", "kytinhthue"),
    "ngan_hang": ("tennh", "tennhang", "tennganhang", "tennhtm", "tennhnop", "nganhang"),
    "hinh_thuc": ("hinhthuc", "hinhthucnop", "htnop", "tenhtnop"),
    "loai_tien": ("loaitien", "matiente", "loaitiente"),
    "so_tien": ("tongtien", "tongsotien", "tongtiennop", "sotien"),
}
_GNT_NHIEU = ("noi_dung", "tieu_muc", "ky_thue")  # nhiều dòng khoản nộp -> ghép


def _gnt_xml(f):
    """Đọc file XML giấy nộp tiền (hoặc zip chứa XML): lấy các thông tin giống Catiso."""
    row = {}
    for _, data in _xml_texts(f)[:3]:
        try:
            r = _root(data)
        except Exception:
            continue
        gt = {}
        for e in r.iter():
            if not isinstance(e.tag, str) or len(e):
                continue
            v = (e.text or "").strip()
            if not v:
                continue
            key = e.tag.split("}")[-1].replace("_", "").lower()
            for col, tags in _GNT_TAG.items():
                if key in tags:
                    gt.setdefault(col, [])
                    if v not in gt[col]:
                        gt[col].append(v)
        for col, vs in gt.items():
            if col in _GNT_NHIEU:
                row[col] = ", ".join(vs)
            elif col == "so_tien":
                row[col] = _num(vs[0])
            elif col in ("ngay_lap", "ngay_nop"):
                m = re.match(r"(\d{4})-(\d{2})-(\d{2})", vs[0])
                row[col] = f"{m[3]}/{m[2]}/{m[1]}" if m else vs[0][:10]
            else:
                row[col] = vs[0]
        if row:
            break
    return row


def gnt(mst):
    d = os.path.join(out_dir(), mst, "to_khai", "gnt")
    rows = [{"so_ct": r["ma_ho_so"], "ngay_nop": r["ngay_nop"], "noi_dung": r["to_khai"] or r["chi_tiet"],
             "trang_thai": r["trang_thai"], "nguon": r["nguon"], "file": r["file"], "ten_file": r["ten_file"]}
            for r in ho_so(mst) if r["la_gnt"]]
    dung = set()

    def col(r, pat):
        return next((v for k, v in r.items() if not k.startswith("_") and v and re.search(pat, k, re.I)), "")
    jp = os.path.join(d, "ds_gnt.json")
    for r in (json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else []):
        raw = [x for x in (r.get("_raw") or []) if x]
        f = (r.get("_files") or [""])[0]
        dung.update(os.path.realpath(x) for x in r.get("_files") or [])
        tien = col(r, r"số tiền|tổng tiền|tiền nộp")
        row = {"so_ct": col(r, r"số giấy nộp tiền|số gnt") or col(r, r"số (chứng từ|tham chiếu)|mã (tham chiếu|giao dịch)"),
               "so_tham_chieu": col(r, r"số tham chiếu|mã giao dịch"), "so_chung_tu": col(r, r"số chứng từ"),
               "ngay_nop": col(r, r"ngày (nộp|lập|gửi|chứng từ)|ngày"),
               "noi_dung": col(r, r"nội dung|tiểu mục|khoản nộp"), "ngan_hang": col(r, r"ngân hàng|nh "),
               "so_tien": _num(tien) if tien else None, "trang_thai": col(r, r"trạng thái|tình trạng"),
               "loai_tien": col(r, r"loại tiền"), "kenh": "eTax",
               "nguon": "Tra cứu GNT", "file": f, "ten_file": os.path.basename(f), "chi_tiet": " | ".join(raw),
               "files": r.get("_files") or []}
        for x in row["files"]:
            if os.path.isfile(x) and re.search(r"\.(xml|zip)$", x, re.I):
                row.update({k: v for k, v in _gnt_xml(x).items() if not row.get(k)})
            if x.lower().endswith(".pdf"):
                row["pdf"] = x
            elif re.search(r"\.(xml|zip)$", x, re.I):
                row["xml"] = x
        rows.append(row)
    for f in sorted(glob.glob(os.path.join(d, "*"))):  # file lẻ chưa gắn dòng nào
        if f.endswith(".json") or os.path.realpath(f) in dung:
            continue
        rows.append({"file": f, "ten_file": os.path.basename(f), "nguon": "File",
                     "ngay_tai": time.strftime("%d/%m/%Y", time.localtime(os.path.getmtime(f))), **_gnt_xml(f)})
    return rows


@app.get("/api/tokhai/ct")
def api_tokhai_ct():
    f = os.path.abspath(request.args["file"])
    if not f.startswith(os.path.abspath(out_dir())) or not os.path.isfile(f):
        abort(404)
    for _, data in _xml_texts(f):
        try:
            r = _root(data)
        except Exception:
            continue
        ct = {}
        for e in r.iter():
            tag = e.tag.split("}")[-1]
            if re.fullmatch(r"ct\d+[a-z]?", tag, re.I) and (e.text or "").strip() and tag.lower() not in ct:
                ct[tag.lower()] = (e.text or "").strip()
        if not ct:
            continue
        info = {k: _first(r, *v) for k, v in {
            "ten_tk": ("tenTKhai",), "mau": ("mauTKhai", "maTKhai"), "ky": ("kyKKhai",), "kieu_ky": ("kieuKy",),
            "loai": ("loaiTKhai",), "lan": ("soLan",), "mst": ("mst",), "ten_nnt": ("tenNNT",),
            "ngay_lap": ("ngayLapTKhai", "ngayKy")}.items()}
        return jsonify(info=info, ct=ct)
    return jsonify(info={}, ct={})


_BK = {}


def _d(s):
    """'dd/mm/yyyy…' hoặc 'yyyy-mm-dd…' -> 'yyyy-mm-dd' ('' nếu không đọc được)."""
    s = str(s or "")
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return f"{m[3]}-{m[2]}-{m[1]}"
    m = re.match(r"\d{4}-\d{2}-\d{2}", s)
    return m[0] if m else ""


def _ky_tk(r):
    """Kỳ của tờ khai -> ('M'|'Q', năm, số tháng/quý) hoặc None."""
    s = str(r.get("ky") or "")
    kk = (r.get("kieu_ky") or "").upper()
    m = re.search(r"(?:Q|Quý\s*)?(\d{1,2})\s*/\s*(\d{4})", s, re.I)
    if not m:
        return None
    q = kk == "Q" or re.search(r"Q|quý", s, re.I)
    return ("Q" if q else "M", int(m[2]), int(m[1]))


def _thang_ky(k):
    """Kỳ -> (từ yyyy-mm-dd, đến yyyy-mm-dd, nhãn)."""
    import calendar
    loai, y, n = k
    m1, m2 = (n, n) if loai == "M" else (3 * n - 2, 3 * n)
    return (f"{y}-{m1:02d}-01", f"{y}-{m2:02d}-{calendar.monthrange(y, m2)[1]:02d}",
            f"{'Tháng' if loai == 'M' else 'Quý'} {n}/{y}")


_HUY = ("Bị thay thế", "Đã hủy")  # không tính vào tổng (đã có HĐ thay thế / đã hủy)


def _tk_gtgt(mst):
    """Tờ khai 01/GTGT đã đọc được chỉ tiêu, mỗi kỳ lấy bản mới nhất."""
    tk = {}
    for r in to_khai(mst):
        if not re.search(r"01/GTGT|842", str(r.get("to_khai") or "")) or r.get("ct24") is None and r.get("ct35") is None:
            continue
        k = _ky_tk(r)
        if not k:
            continue
        cu = tk.get(k)
        if not cu or (str(r.get("ngay_lap") or ""), str(r.get("lan") or "")) > (str(cu.get("ngay_lap") or ""), str(cu.get("lan") or "")):
            tk[k] = r
    return tk


def tong_quan(mst, tu, den):
    mua = [r for r in invoices(mst, "mua") if r.get("trang_thai") not in _HUY]
    ban = [r for r in invoices(mst, "ban") if r.get("trang_thai") not in _HUY]
    tk = _tk_gtgt(mst)
    gnts = gnt(mst)
    # kỳ: theo tờ khai (tháng/quý); chưa có tờ khai -> theo tháng
    kieu = "Q" if any(k[0] == "Q" for k in tk) else "M"
    y1, m1, y2, m2 = int(tu[:4]), int(tu[5:7]), int(den[:4]), int(den[5:7])
    ds_ky, y, m = [], y1, m1
    while (y, m) <= (y2, m2):
        k = ("Q", y, (m - 1) // 3 + 1) if kieu == "Q" else ("M", y, m)
        if k not in ds_ky:
            ds_ky.append(k)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    num = lambda v: v if isinstance(v, (int, float)) else (_num(v) or 0)
    rows = []
    for k in ds_ky:
        a, b, nhan = _thang_ky(k)
        trong = lambda r: a <= _d(r.get("ngay")) <= b
        hm, hb = [r for r in mua if trong(r)], [r for r in ban if trong(r)]
        t = tk.get(k) or {}
        g = [r for r in gnts if a <= _d(r.get("ngay_nop")) <= b]
        row = {"ky": nhan, "tu": a, "den": b, "so_mua": len(hm), "so_ban": len(hb),
               "hd_23": sum(num(r.get("chua_thue")) for r in hm), "hd_24": sum(num(r.get("thue")) for r in hm),
               "hd_34": sum(num(r.get("chua_thue")) for r in hb), "hd_35": sum(num(r.get("thue")) for r in hb),
               "co_tk": bool(t), "tk_ten": t.get("to_khai", ""), "tk_lan": t.get("lan", ""),
               "gnt_nop": sum(num(r.get("so_tien")) for r in g), "so_gnt": len(g)}
        for c in ("23", "24", "34", "35", "40", "43"):
            row[f"tk_{c}"] = t.get(f"ct{c}")
        for c in ("23", "24", "34", "35"):
            row[f"lech_{c}"] = (row[f"hd_{c}"] - row[f"tk_{c}"]) if row[f"tk_{c}"] is not None else None
        row["phai_nop"] = row["tk_40"] if row["tk_40"] is not None else max(row["hd_35"] - row["hd_24"], 0)
        rows.append(row)
    return rows


def canh_bao(mst, tu, den):
    tk = _tk_gtgt(mst)
    da_kk = {}
    for k in tk:
        a, b, nhan = _thang_ky(k)
        da_kk[(a, b)] = nhan
    ky_cua = lambda d: next((n for (a, b), n in da_kk.items() if a <= d <= b), "")
    out = []
    for loai in ("mua", "ban"):
        for r in invoices(mst, loai):
            d = _d(r.get("ngay"))
            if not (tu <= d <= den):
                continue
            hd = {"loai": "Mua vào" if loai == "mua" else "Bán ra", "ngay": d, "ky_hieu": r.get("ky_hieu"), "so": r.get("so"),
                  "mst_dt": r.get("mst_ban") if loai == "mua" else r.get("mst_mua"),
                  "ten_dt": r.get("ten_ban") if loai == "mua" else r.get("ten_mua"),
                  "tong": r.get("tong"), "file": r.get("file", ""), "key": r.get("key")}
            tt = r.get("trang_thai") or ""
            if tt in ("Bị thay thế", "Bị điều chỉnh", "Đã hủy"):
                kk = ky_cua(d)
                out.append({**hd, "muc": "cao" if kk else "tb", "nhom": f"HĐ {tt.lower()}",
                            "mo_ta": (f"Đã kê khai ở tờ khai {kk} nhưng HĐ nay {tt.lower()} – xem lại/khai bổ sung" if kk
                                      else f"HĐ {tt.lower()} – không kê khai / kê khai theo HĐ thay thế, điều chỉnh")})
            tong = r.get("tong") if isinstance(r.get("tong"), (int, float)) else (_num(r.get("tong")) or 0)
            httt = (r.get("httt") or "").strip()
            if loai == "mua" and tong >= 5_000_000 and httt and tt not in ("Bị thay thế", "Đã hủy") and \
                    re.search(r"tiền mặt|\bTM\b", httt, re.I) and not re.search(r"chuyển khoản|\bCK\b|ngân hàng|thẻ", httt, re.I):
                out.append({**hd, "muc": "cao", "nhom": "Tiền mặt ≥ 5 triệu",
                            "mo_ta": f"HĐ {tong:,.0f}đ ghi thanh toán '{httt}' – từ 5 triệu phải thanh toán không dùng tiền mặt mới được khấu trừ".replace(",", ".")})
            if loai == "mua" and not r.get("file") and r.get("trang_thai") not in _HUY:
                out.append({**hd, "muc": "thap", "nhom": "Chưa có XML", "mo_ta": "Chưa tải được file XML – chưa kiểm tra được nội dung"})
            if loai == "mua" and r.get("khac_ky"):
                out.append({**hd, "muc": "tb", "nhom": "Thay thế/điều chỉnh khác kỳ", "mo_ta": r.get("lq_note") or ""})
    # đối chiếu tờ khai
    for row in tong_quan(mst, tu, den):
        for c, ten in (("24", "thuế GTGT mua vào [24]"), ("35", "thuế GTGT bán ra [35]"), ("34", "doanh thu bán ra [34]")):
            l = row.get(f"lech_{c}")
            if l is not None and abs(l) >= 1000:
                out.append({"loai": "Tờ khai", "ngay": row["tu"], "ky_hieu": row["ky"], "so": "", "mst_dt": "", "ten_dt": row.get("tk_ten", ""),
                            "tong": l, "muc": "cao" if c != "24" else "tb", "nhom": "Lệch tờ khai",
                            "mo_ta": f"{row['ky']}: {ten} trên HĐ {row['hd_' + c]:,.0f} ≠ tờ khai {row['tk_' + c]:,.0f} (lệch {l:,.0f})".replace(",", ".")})
    thu = {"cao": 0, "tb": 1, "thap": 2}
    out.sort(key=lambda x: (thu.get(x["muc"], 3), x["ngay"]))
    return out


@app.get("/api/data/<kind>")
def api_data(kind):
    mst = request.args["mst"]
    if kind == "invoices":
        return jsonify(invoices(mst, request.args.get("loai", "mua")))
    if kind == "tokhai":
        return jsonify(to_khai(mst))
    if kind == "gnt":
        return jsonify(gnt(mst))
    if kind == "tongquan":
        return jsonify(tong_quan(mst, request.args["tu"], request.args["den"]))
    if kind == "canhbao":
        return jsonify(canh_bao(mst, request.args["tu"], request.args["den"]))
    if kind == "bangke":
        from bang_ke import doc_thu_muc
        d = os.path.join(out_dir(), mst, "hoa_don", f"xml_{request.args.get('loai', 'mua')}")
        if not os.path.isdir(d):
            return jsonify([])
        dau = (tuple(sorted((e.name, e.stat().st_mtime) for e in os.scandir(d) if e.is_file())), _mt(os.path.join(d, "chi_tiet_cong"), os.path.join(d, "chi_tiet_pdf")))
        if _BK.get(d, (None,))[0] != dau:
            _BK[d] = (dau, doc_thu_muc(d))
        return jsonify(_BK[d][1])
    abort(404)


@app.post("/api/export")
def api_export():
    """Nhận {title, cols:[[key,label]], rows} -> trả file Excel."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    d = request.json
    wb = Workbook()
    ws = wb.active
    ws.title = d.get("title", "Dữ liệu")[:30]
    ws.append([c[1] for c in d["cols"]])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E9A")
    from openpyxl.styles import Font as _F
    for r in d["rows"]:
        vals = [r.get(c[0]) for c in d["cols"]]
        ws.append([v.get("text") if isinstance(v, dict) else v for v in vals])
        if r.get("mau") in ("tt", "dc"):  # HĐ thay thế khác kỳ: nền vàng; điều chỉnh khác kỳ: chữ đỏ
            for cell in ws[ws.max_row]:
                if r["mau"] == "tt":
                    cell.fill = PatternFill("solid", fgColor="FFF59D")
                else:
                    cell.font = Font(color="C62828", bold=True)
        for j, v in enumerate(vals, 1):
            if isinstance(v, dict) and v.get("url"):
                cell = ws.cell(row=ws.max_row, column=j)
                u = v["url"]
                cell.hyperlink = u if re.match(r"https?://", u) else "file:///" + u.replace("\\", "/")
                cell.font = _F(color="0563C1", underline="single")
    tong = [i for i, c in enumerate(d["cols"], 1) if c[0] in (d.get("sums") or [])]
    if tong and d["rows"]:  # dòng TỔNG CỘNG cuối bảng (công thức SUM)
        n = ws.max_row
        ws.append([])
        so_bo = sum(r.get("trang_thai") == "Bị thay thế" for r in d["rows"]) if d.get("bo_tt") else 0
        cot_tt = next((get_column_letter(i) for i, c in enumerate(d["cols"], 1) if c[0] == "trang_thai"), None)
        ws.cell(row=n + 1, column=1, value=f"TỔNG CỘNG ({len(d['rows']) - so_bo} dòng"
                + (f", không cộng {so_bo} HĐ bị thay thế)" if so_bo else ")"))
        for i in tong:
            L = get_column_letter(i)
            ct = f"=SUBTOTAL(9,{L}2:{L}{n})"
            if so_bo and cot_tt:  # trừ HĐ bị thay thế, vẫn chạy đúng khi lọc trong Excel
                ct += (f"-SUMPRODUCT(SUBTOTAL(9,OFFSET({L}2,ROW({L}2:{L}{n})-ROW({L}2),0))"
                       f"*({cot_tt}2:{cot_tt}{n}=\"Bị thay thế\"))")
            ws.cell(row=n + 1, column=i, value=ct)
        for cell in ws[n + 1]:
            cell.font = Font(bold=True, color="0D3C84")
            cell.fill = PatternFill("solid", fgColor="EEF4FF")
    for i, c in enumerate(d["cols"], 1):
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(50, len(c[1]) + 6))
        if any(isinstance(r.get(c[0]), (int, float)) for r in d["rows"]):
            for cell in ws.iter_cols(min_col=i, max_col=i, min_row=2):
                for x in cell:
                    x.number_format = "#,##0"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(d['cols']))}{len(d['rows']) + 1}"
    if d.get("save", True):  # cửa sổ app không tải file kiểu trình duyệt -> ghi thẳng ra thư mục rồi mở
        thu_muc = os.path.join(out_dir(), "Xuat_Excel")
        os.makedirs(thu_muc, exist_ok=True)
        ten = re.sub(r'[\\/:*?"<>|]+', "_", d.get("title", "du_lieu"))
        fp = os.path.join(thu_muc, f"{ten}_{time.strftime('%Y%m%d_%H%M%S')}.xlsx")
        wb.save(fp)
        _mo(fp)
        return jsonify(ok=True, path=fp)
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return send_file(bio, as_attachment=True, download_name=f"{d.get('title', 'du_lieu')}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ================= tự cập nhật =================
UPD = {"state": "", "pct": 0, "msg": ""}


def _ver(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3])


def _latest():
    import requests
    r = requests.get(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest", timeout=15,
                     headers={"Accept": "application/vnd.github+json", "User-Agent": "ThueDienTu"})
    if r.status_code == 404:
        raise RuntimeError("Không đọc được bản phát hành (kho mã đang để riêng tư?)")
    r.raise_for_status()
    j = r.json()
    asset = next((a for a in j.get("assets", []) if a["name"].lower().endswith(".exe")), None)
    return {"version": j["tag_name"].lstrip("v"), "notes": j.get("body") or "",
            "url": asset and asset["browser_download_url"], "size": asset and asset["size"]}


@app.get("/api/update/check")
def api_update_check():
    try:
        l = _latest()
    except Exception as e:
        return jsonify(error=str(e), current=VERSION)
    return jsonify(current=VERSION, latest=l["version"], notes=l["notes"],
                   new=_ver(l["version"]) > _ver(VERSION) and bool(l["url"]))


def _do_update():
    import requests, subprocess, tempfile
    try:
        l = _latest()
        UPD.update(state="download", pct=0, msg=f"Đang tải bản {l['version']}...")
        fp = os.path.join(tempfile.gettempdir(), f"HDMAX-Setup-{l['version']}.exe")
        with requests.get(l["url"], stream=True, timeout=60, headers={"User-Agent": "ThueDienTu"}) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or l["size"] or 0)
            done = 0
            with open(fp + ".part", "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        UPD["pct"] = int(done * 100 / total)
        os.replace(fp + ".part", fp)
        UPD.update(state="install", pct=100, msg="Đang cài đặt, ứng dụng sẽ tự mở lại...")
        if sys.platform != "win32":
            raise RuntimeError("Chỉ cập nhật tự động trên Windows")
        subprocess.Popen([fp, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                          "/CLOSEAPPLICATIONS", "/UPDATE"], close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        time.sleep(2)
        os._exit(0)  # thoát để bộ cài ghi đè file
    except Exception as e:
        UPD.update(state="error", msg=f"Cập nhật lỗi: {e}")


@app.post("/api/update/install")
def api_update_install():
    if JOB.running:
        return jsonify(error="Đang tải dữ liệu, chờ xong rồi cập nhật"), 409
    if UPD["state"] in ("download", "install"):
        return jsonify(ok=True)
    threading.Thread(target=_do_update, daemon=True).start()
    return jsonify(ok=True)


@app.get("/api/update/status")
def api_update_status():
    return jsonify(UPD)


# ================= khởi động =================
def selftest():
    """Kiểm tra bản đóng gói có đủ thư viện (dùng khi build)."""
    import ddddocr, openpyxl, requests, captcha, bang_ke, tai_hoa_don, tai_to_khai  # noqa
    from playwright._impl._driver import compute_driver_executable
    drv = compute_driver_executable()
    drv = drv[0] if isinstance(drv, tuple) else drv
    assert os.path.exists(drv), f"thiếu playwright driver: {drv}"
    assert os.path.exists(os.path.join(HOME, "web", "index.html")), "thiếu web/index.html"
    assert captcha._map, "thiếu captcha_map.json"
    ocr = ddddocr.DdddOcr(show_ad=False)
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    ocr.classification(png)
    import keyring
    keyring.get_keyring()
    t = threading.Thread(target=lambda: app.run(port=PORT), daemon=True)
    t.start()
    time.sleep(2)
    import urllib.request
    html = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/").read().decode()
    assert "HDMAX" in html
    json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/config").read())
    if "--browser" in sys.argv:  # thử mở Edge qua Playwright trong bản đóng gói
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge", headless=True)
            p = b.new_page()
            p.set_content("<title>ok</title>")
            assert p.title() == "ok"
            b.close()
        print("Edge OK")
    with open(os.path.join(DATA, "selftest.txt"), "w") as f:
        f.write("OK")
    print("SELFTEST OK")


def gdt_check():
    """Kiểm tra thật với cổng hóa đơn (không đăng nhập): mở trang, lấy captcha qua API, OCR."""
    import tai_hoa_don, captcha
    c = tai_hoa_don.GdtClient(os.path.join(DATA, "profiles_hd", "_check"))
    try:
        for i in range(5):
            key, svg = c.get_captcha()
            sigs = captcha.char_sigs(svg)
            print(f"captcha {i + 1}: {len(sigs)} ký tự, bảng={captcha.solve(svg)}, OCR={captcha.ocr(c.svg_png(svg))}")
            print("SVG:", svg)
        print("GDT CHECK OK")
    finally:
        c.close()


def dvc_check():
    """Kiểm tra form đăng nhập dichvucong thật (KHÔNG gửi đăng nhập): mở form, đọc captcha ảnh."""
    import tai_to_khai
    d = tai_to_khai.Dvc(os.path.join(DATA, "profiles_dvc", "_check"))
    try:
        p = d.page
        p.goto(tai_to_khai.BASE + "login", wait_until="domcontentloaded", timeout=60000)
        p.wait_for_timeout(1500)
        p.locator("[onclick*='dangNhapLDAP']:visible").first.click()
        d.chon_doi_tuong("x-QL")
        m = p.locator("#modalLdap")
        for n in ("tenDN", "matKhau", "captcha"):
            m.locator(f"input[name='{n}']").wait_for(state="visible", timeout=10000)
        p.wait_for_function("()=>{const i=document.querySelector('#image-capt');return i&&i.complete&&i.naturalWidth>0}",
                            timeout=10000)
        png = m.locator("#image-capt").screenshot()
        import base64
        print("captcha OCR =", d.ocr_img(m.locator("#image-capt")), "| PNG:", base64.b64encode(png).decode())
        print("DVC CHECK OK")
    finally:
        d.close()


def _auto_den_han(au, now):
    """Đã tới giờ tự tải chưa (chạy bù nếu lúc đó máy tắt)."""
    from datetime import datetime, timedelta
    if not au.get("bat"):
        return False
    try:
        h, mi = (int(x) for x in (au.get("gio") or "07:30").split(":"))
    except ValueError:
        h, mi = 7, 30
    moc = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if au.get("kieu") == "tuan":  # mốc gần nhất của thứ đã chọn (0 = thứ 2)
        moc -= timedelta(days=(now.weekday() - int(au.get("thu", 0))) % 7)
        if moc > now:
            moc -= timedelta(days=7)
    elif moc > now:
        moc -= timedelta(days=1)
    cuoi = au.get("cuoi") or ""
    return cuoi < moc.strftime("%Y-%m-%d %H:%M")


def auto_loop():
    """Luồng nền: tới lịch thì tự tải cho tất cả MST (từ đầu tháng trước tới hôm nay)."""
    from datetime import datetime, timedelta
    time.sleep(60)  # chờ app mở xong
    while True:
        try:
            c = load_cfg()
            au = c.get("auto") or {}
            now = datetime.now()
            if not JOB.running and c.get("accounts") and _auto_den_han(au, now):
                dau = (now.replace(day=1) - timedelta(days=1)).replace(day=1)
                jobs = au.get("jobs") or ["mua", "ban"]
                au["cuoi"] = now.strftime("%Y-%m-%d %H:%M")
                c["auto"] = au
                save_cfg(c)
                JOB.running, JOB.log, JOB.status = True, [], "Tự tải định kỳ"
                JOB.auto = now.strftime("%d/%m/%Y %H:%M")
                worker({"msts": [a["mst"] for a in c["accounts"]], "jobs": jobs, "tu": dau.strftime("%d/%m/%Y"),
                        "den": now.strftime("%d/%m/%Y"), "xml": True, "an": True, "hien": False, "thieu": True})
                c = load_cfg()
                c.setdefault("auto", {})["ket_qua"] = f"{JOB.auto}: {JOB.status}"
                save_cfg(c)
        except Exception:
            traceback.print_exc(file=sys.__stderr__)
        time.sleep(60)


def khoi_dong_windows(bat):
    """Bật/tắt chạy HDMAX (thu nhỏ) khi mở máy – ghi khóa Run của người dùng hiện tại."""
    if os.name != "nt":
        return False
    import winreg
    k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    try:
        if bat:
            exe = sys.executable if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
            winreg.SetValueEx(k, "HDMAX", 0, winreg.REG_SZ, (f'"{exe}"' if getattr(sys, "frozen", False) else exe) + " --nen")
        else:
            try:
                winreg.DeleteValue(k, "HDMAX")
            except FileNotFoundError:
                pass
    finally:
        winreg.CloseKey(k)
    return True


@app.get("/api/auto")
def api_auto_get():
    au = load_cfg().get("auto") or {}
    return jsonify({"bat": False, "kieu": "ngay", "thu": 0, "gio": "07:30", "jobs": ["mua", "ban"], "khoi_dong": False, **au})


@app.post("/api/auto")
def api_auto_set():
    d = request.json or {}
    c = load_cfg()
    au = c.get("auto") or {}
    for f in ("bat", "kieu", "thu", "gio", "jobs", "khoi_dong"):
        if f in d:
            au[f] = d[f]
    if d.get("bat") and not au.get("cuoi"):
        au["cuoi"] = time.strftime("%Y-%m-%d %H:%M")  # bật lần đầu: chờ tới lịch kế tiếp
    c["auto"] = au
    save_cfg(c)
    loi = ""
    try:
        khoi_dong_windows(bool(au.get("khoi_dong")))
    except Exception as e:
        loi = str(e)
    return jsonify(ok=True, loi=loi)


def main():
    threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
    threading.Thread(target=auto_loop, daemon=True).start()
    time.sleep(1)
    url = f"http://127.0.0.1:{PORT}/?v={VERSION}"
    try:
        import webview
        webview.create_window(f"HDMAX {VERSION}", url, width=1400, height=860, maximized="--nen" not in sys.argv,
                              minimized="--nen" in sys.argv)
        webview.start()
    except ImportError:
        import webbrowser
        webbrowser.open(url)
        print("Đang chạy tại", url, "- đóng cửa sổ này để thoát.")
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    if "--dvc-check" in sys.argv:
        try:
            dvc_check()
            os._exit(0)
        except Exception:
            traceback.print_exc()
            os._exit(1)
    if "--gdt-check" in sys.argv:
        try:
            gdt_check()
            os._exit(0)
        except Exception:
            traceback.print_exc()
            os._exit(1)
    if "--selftest" in sys.argv:
        try:
            selftest()
            os._exit(0)
        except Exception:
            traceback.print_exc()
            os._exit(1)
    if "--no-window" in sys.argv:
        app.run(port=PORT)
    else:
        main()
