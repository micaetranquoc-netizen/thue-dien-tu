"""Khảo sát dichvucong.gdt.gov.vn (không đăng nhập): ghi lại các request, form, link, API trong JS."""
import re, json, sys
from playwright.sync_api import sync_playwright

URLS = ["https://dichvucong.gdt.gov.vn/tthc/tchs", "https://dichvucong.gdt.gov.vn/tthc/home"]
reqs = []
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=False, args=["--window-position=-32000,-32000"])
    p = b.new_page(locale="vi-VN")
    p.on("request", lambda r: reqs.append((r.method, r.url, r.resource_type, (r.post_data or "")[:300])))
    for u in URLS:
        reqs.clear()
        try:
            p.goto(u, wait_until="networkidle", timeout=60000)
        except Exception as e:
            print("GOTO ERR", u, e)
        p.wait_for_timeout(3000)
        print("\n######## URL", u, "->", p.url, "| title:", p.title())
        for m, url, t, body in reqs:
            if t in ("xhr", "fetch", "document") or "api" in url.lower():
                print("REQ", m, t, url[:250], body)
        print("INPUTS:")
        for el in p.query_selector_all("input, select, button"):
            try:
                print("  ", el.evaluate("e=>e.tagName+' id='+e.id+' name='+(e.name||'')+' type='+(e.type||'')+' ph='+(e.placeholder||'')+' txt='+(e.innerText||'').slice(0,40)"))
            except Exception:
                pass
        print("IMGS:", [i.get_attribute("src")[:150] for i in p.query_selector_all("img") if i.get_attribute("src")][:30])
        print("LINKS:")
        for a in p.query_selector_all("a"):
            t = (a.inner_text() or "").strip().replace("\n", " ")[:60]
            h = a.get_attribute("href") or ""
            if t or h:
                print("  ", t, "|", h[:150])
        scripts = [s.get_attribute("src") for s in p.query_selector_all("script") if s.get_attribute("src")]
        print("SCRIPTS:", scripts)
        for s in scripts:
            if not s.startswith("http"):
                s = "https://dichvucong.gdt.gov.vn" + (s if s.startswith("/") else "/" + s)
            if "dichvucong" not in s:
                continue
            try:
                js = p.evaluate("u=>fetch(u).then(r=>r.text())", s)
            except Exception as e:
                print("JS ERR", s, e); continue
            found = sorted(set(re.findall(r"""["'`](/?(?:api|tthc|dvc|tchs|ws|rest|service)[A-Za-z0-9_./\-{}$]*)["'`]""", js)))
            print("JS", s, len(js), "paths:", found[:300])
            for kw in ("captcha", "Captcha", "tokhai", "giayNopTien", "gnt", "chungTu", "traCuu", "tchs", "login", "dangNhap", "baseURL", "baseUrl"):
                for m in list(re.finditer(kw, js))[:3]:
                    print("  CTX", kw, ":", js[max(0, m.start() - 120): m.start() + 160].replace("\n", " "))
    b.close()
