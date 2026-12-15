"""Giải captcha SVG của hoadondientu.gdt.gov.vn (dạng svg-captcha).
Mỗi ký tự là 1 <path> có fill; chuỗi lệnh (M,L,Q,Z...) đặc trưng cho từng glyph.
Ký tự lạ -> hỏi người dùng 1 lần rồi tự học vào captcha_map.json."""
import json, os, re

import sys
_BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
_BUNDLED = os.path.join(_BASE, "captcha_map.json")
# bảng học thêm được lưu ở thư mục dữ liệu người dùng (ghi được khi đã cài vào Program Files)
MAP_FILE = os.path.join(os.environ.get("THUEDIENTU_DATA", _BASE), "captcha_map.json")
_map = {}
for _p in (_BUNDLED, MAP_FILE):
    if os.path.exists(_p):
        _map.update(json.load(open(_p, encoding="utf-8")))


def _char_paths(svg):
    out = []
    for tag in re.findall(r"<path[^>]*>", svg):
        if 'fill="none"' in tag:          # đường nhiễu
            continue
        m = re.search(r'\sd="([^"]+)"', tag)
        if not m:
            continue
        d = m.group(1)
        x = float(re.match(r"M\s*([-\d.]+)", d).group(1))
        out.append((x, re.sub(r"[^A-Za-z]", "", d)))
    return [sig for _, sig in sorted(out)]


def solve(svg, interactive=True):
    sigs = _char_paths(svg)
    if any(s not in _map for s in sigs):
        if not interactive:
            return None
        print(f"Captcha có ký tự chưa biết ({sum(s not in _map for s in sigs)}/{len(sigs)}) -> hỏi người dùng")
        if os.environ.get("THUEDIENTU_GUI"):
            ans = input("CAPTCHA_SVG:" + svg).strip()
        else:
            path = os.path.join(os.path.dirname(MAP_FILE), "captcha_chua_biet.svg")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w", encoding="utf-8").write(svg)
            ans = input(f"Captcha lạ, mở {path} và nhập mã ({len(sigs)} ký tự): ").strip()
        if len(ans) == len(sigs):
            for s, c in zip(sigs, ans):
                _map[s] = c
            json.dump(_map, open(MAP_FILE, "w", encoding="utf-8"))
        return ans
    return "".join(_map[s] for s in sigs)
