"""Giải captcha SVG của hoadondientu.gdt.gov.vn.

Mỗi ký tự là một <path> có màu (đường nhiễu có fill="none"). Dãy lệnh vẽ
(M, Q, Z...) của một ký tự luôn giống nhau, nên làm "chữ ký" để tra bảng.
- Có trong bảng -> giải ngay, chính xác.
- Chưa có -> đọc ảnh bằng OCR (ddddocr); đăng nhập thành công thì học mẫu vào bảng.
- OCR không được -> hỏi người dùng (hiện ảnh trong ứng dụng).
Bảng học được lưu ở thư mục dữ liệu người dùng (captcha_map.json).
"""
import json, os, re, sys

_BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
_BUNDLED = os.path.join(_BASE, "captcha_map.json")
MAP_FILE = os.path.join(os.environ.get("THUEDIENTU_DATA", _BASE), "captcha_map.json")
_map = {}
for _p in (_BUNDLED, MAP_FILE):
    if os.path.exists(_p):
        try:
            _map.update(json.load(open(_p, encoding="utf-8")))
        except Exception:
            pass

_OCR = None


def char_sigs(svg):
    """Chữ ký các ký tự, xếp theo vị trí x từ trái sang phải."""
    out = []
    for tag in re.findall(r"<path\b[^>]*>", svg or ""):
        if re.search(r'fill="none"', tag):
            continue
        m = re.search(r'\sd="([^"]+)"', tag)
        if not m:
            continue
        d = m.group(1)
        x = re.match(r"\s*M\s*([-\d.]+)", d)
        if not x:
            continue
        out.append((float(x.group(1)), re.sub(r"[^A-Za-z]", "", d)))
    return [s for _, s in sorted(out)]


def solve(svg, interactive=False):
    sigs = char_sigs(svg)
    if sigs and all(s in _map for s in sigs):
        return "".join(_map[s] for s in sigs)
    return ask_user(svg) if interactive else None


def merge(svg, ocr_text):
    """Ghép kết quả OCR với các ký tự đã học (ký tự đã học luôn đúng)."""
    sigs = char_sigs(svg)
    if len(sigs) != len(ocr_text):
        return ocr_text
    return "".join(_map.get(s, ch) for s, ch in zip(sigs, ocr_text))


def learn(svg, code):
    """Gọi khi captcha đã được cổng chấp nhận: ghi nhớ mẫu từng ký tự."""
    sigs = char_sigs(svg)
    if not code or len(sigs) != len(code):
        return
    changed = False
    for s, ch in zip(sigs, code):
        if _map.get(s) != ch:
            _map[s] = ch
            changed = True
    if changed:
        try:
            os.makedirs(os.path.dirname(MAP_FILE), exist_ok=True)
            json.dump(_map, open(MAP_FILE, "w", encoding="utf-8"))
        except Exception:
            pass


def ocr(png):
    """Đọc mã từ ảnh PNG bằng ddddocr (chỉ chữ in hoa + số)."""
    global _OCR
    try:
        if _OCR is None:
            import ddddocr
            _OCR = ddddocr.DdddOcr(show_ad=False)
        txt = _OCR.classification(png)
        return re.sub(r"[^A-Za-z0-9]", "", str(txt)).upper() or None
    except Exception as e:
        print(f"OCR lỗi: {e}")
        return None


def ask_user(svg):
    """Nhờ người dùng nhập mã (ứng dụng hiện ảnh captcha)."""
    if os.environ.get("THUEDIENTU_GUI"):
        return input("CAPTCHA_SVG:" + svg).strip().upper()
    path = os.path.join(os.path.dirname(MAP_FILE), "captcha_chua_biet.svg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write(svg)
    return input(f"Mở {path} và nhập mã captcha: ").strip().upper()
