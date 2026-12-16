import os, sys, base64, re
sys.path.insert(0, os.getcwd())
os.environ["THUEDIENTU_DATA"] = os.path.join(os.getcwd(), "_data")
import tai_to_khai
d = tai_to_khai.Dvc(os.path.join(os.getcwd(), "_data", "prof"))
p = d.page
try:
    p.goto(tai_to_khai.BASE + "login", wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(2500)
    print("URL", p.url)
    els = p.locator("[onclick*='dangNhapLDAP']")
    print("số phần tử dangNhapLDAP:", els.count(), [e.is_visible() for e in els.all()])
    print("JS dangNhapLDAP:", p.evaluate("()=>typeof dangNhapLDAP=='function'?dangNhapLDAP.toString().slice(0,1500):'none'"))
    p.locator("[onclick*='dangNhapLDAP']:visible").first.click()
    p.wait_for_timeout(1500)
    print("MODALHTML:", p.evaluate("""()=>[...document.querySelectorAll('.modal')].filter(m=>m.innerText.includes('Doanh nghiệp')).map(m=>m.id+' cls='+m.className+' :: '+m.outerHTML.replace(/\\s+/g,' ').slice(0,3000)).join(' ####### ')"""))
    print("FN:", p.evaluate("()=>['dangNhapLDAP','chonDoiTuong','loginDN','loginCN'].map(f=>f+'='+(typeof window[f]=='function'?window[f].toString().slice(0,800):'-')).join(' || ')"))
    d.chon_doi_tuong("0101234567-QL")
    p.wait_for_timeout(2000)
    print("modalLdap class:", p.evaluate("()=>{const m=document.getElementById('modalLdap');return m?m.className+' display='+getComputedStyle(m).display:'none'}"))
    for n in ("tenDN", "matKhau", "captcha"):
        l = p.locator(f"#modalLdap input[name='{n}']")
        print(n, "count", l.count(), "visible", l.first.is_visible() if l.count() else None)
    print("img src:", p.evaluate("()=>{const i=document.querySelector('#image-capt');return i?(i.src.slice(0,120)+' w='+i.naturalWidth):'none'}"))
    print("SHOT:", base64.b64encode(p.screenshot()).decode())
    try:
        img = p.locator("#image-capt")
        print("captcha OCR =", d.ocr_img(img), "| PNG:", base64.b64encode(img.screenshot()).decode())
    except Exception as e:
        print("img err", e)
finally:
    d.close()
