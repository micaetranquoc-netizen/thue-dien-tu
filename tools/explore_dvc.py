"""Khảo sát form đăng nhập dichvucong.gdt.gov.vn (không đăng nhập)."""
import re
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=False, args=["--window-position=-32000,-32000"])
    p = b.new_page(locale="vi-VN")
    reqs = []
    p.on("request", lambda r: reqs.append(f"{r.method} {r.resource_type} {r.url[:200]} {(r.post_data or '')[:300]}"))
    p.goto("https://dichvucong.gdt.gov.vn/tthc/login", wait_until="networkidle", timeout=60000)
    p.wait_for_timeout(2000)
    print("URL", p.url)
    for f in p.query_selector_all("form"):
        h = f.evaluate("e=>e.outerHTML")
        h = re.sub(r"\s+", " ", h)
        print("FORM", len(h), h[:4000])
        print("-----")
    for s in p.query_selector_all("select"):
        print("SELECT", s.get_attribute("name"), s.evaluate("e=>[...e.options].map(o=>o.value+'='+o.text.trim()).join(' | ')"))
    for i in p.query_selector_all("img"):
        src = i.get_attribute("src") or ""
        if "aptcha" in src or "Captcha" in (i.get_attribute("id") or ""):
            print("CAPIMG", i.get_attribute("id"), src[:200])
    print("REQS:"); [print("  ", r) for r in reqs if "image" not in r and "stylesheet" not in r and "font" not in r]
    # nội dung JS liên quan đăng nhập
    for s in [x.get_attribute("src") for x in p.query_selector_all("script") if x.get_attribute("src")]:
        if "dichvucong" in s or s.startswith("/"):
            u = s if s.startswith("http") else "https://dichvucong.gdt.gov.vn" + s
            try:
                js = p.evaluate("u=>fetch(u).then(r=>r.text())", u)
            except Exception:
                continue
            for kw in ("tenDNCbt", "matKhauCbt", "captchaCbt", "_domain", "dangNhap", "doLogin", "j_spring", "/login"):
                for m in list(re.finditer(re.escape(kw), js))[:2]:
                    print("CTX", u.split("/")[-1], kw, ":", js[max(0, m.start() - 200): m.start() + 300].replace("\n", " "))
    # inline scripts
    for x in p.query_selector_all("script:not([src])"):
        t = x.inner_text()
        if any(k in t for k in ("captcha", "login", "Login", "domain")):
            print("INLINE", re.sub(r"\s+", " ", t)[:2500])
    b.close()
