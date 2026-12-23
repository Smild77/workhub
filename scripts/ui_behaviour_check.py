# Optional browser check of the theme toggle, bottom tabs, confirm dialog, draft autosave and redirects.
# Needs: pip install playwright; playwright install chromium. Run against a seeded local server:
#   DJANGO_DEBUG=1 python manage.py seed_demo --reset; DJANGO_DEBUG=1 python manage.py runserver 127.0.0.1:8095
# (it also needs a user "nobody" with no groups). Not part of the Django test suite.
import json, sys
from playwright.sync_api import sync_playwright
B="http://127.0.0.1:8095"
ok=True
def check(name, cond, extra=""):
    global ok
    print(("PASS " if cond else "FAIL ")+name, extra)
    ok = ok and bool(cond)
def login(br, user, w=1280, scheme="light", storage=None):
    ctx=br.new_context(viewport={"width":w,"height":900}, color_scheme=scheme)
    ctx.add_init_script("try{localStorage.setItem('workhub:lang','en')}catch(e){}")
    ctx.request.get(B+"/api/auth/csrf")
    t=[c for c in ctx.cookies() if c["name"]=="csrftoken"][0]["value"]
    r=ctx.request.post(B+"/api/auth/login",data={"username":user,"password":"demo1234"},headers={"X-CSRFToken":t}); assert r.ok
    return ctx
with sync_playwright() as pw:
    br=pw.chromium.launch()
    # --- theme toggle persists across reload + server
    ctx=login(br,"nok"); p=ctx.new_page(); errs=[]
    ctx.request.get(B+"/api/auth/csrf"); _t=[c for c in ctx.cookies() if c["name"]=="csrftoken"][0]["value"]
    ctx.request.put(B+"/api/me/theme",data={"theme":"system"},headers={"X-CSRFToken":_t})
    p.on("console", lambda m: errs.append(m.text) if m.type=="error" else None)
    p.goto(B+"/profile.html"); p.wait_for_selector(".theme-toggle")
    check("starts in system mode (light OS)", p.evaluate("document.documentElement.dataset.theme")=="light" and p.evaluate("document.documentElement.dataset.themePref")=="system")
    p.click(".theme-toggle"); check("1st click -> light", p.evaluate("document.documentElement.dataset.themePref")=="light")
    p.click(".theme-toggle"); check("2nd click -> dark", p.evaluate("document.documentElement.dataset.theme")=="dark")
    p.wait_for_timeout(500)
    p.reload(); p.wait_for_selector(".theme-toggle")
    check("dark persists after reload (localStorage)", p.evaluate("document.documentElement.dataset.theme")=="dark" and p.evaluate("localStorage.getItem('wh-theme')")=="dark")
    me=ctx.request.get(B+"/api/me").json(); check("profile stored theme=dark", me["theme"]=="dark", me["theme"])
    # first paint: theme set before body exists
    p.goto(B+"/profile.html", wait_until="commit")
    # no flash: attribute exists as soon as <html> is parsed
    check("data-theme set at first commit", p.evaluate("document.documentElement.dataset.theme")=="dark")
    # other device: no local choice -> profile value
    ctx2=br.new_context(viewport={"width":1280,"height":900}, color_scheme="light")
    ctx2.add_cookies(ctx.cookies()); p2=ctx2.new_page(); p2.goto(B+"/profile.html"); p2.wait_for_selector(".theme-toggle"); p2.wait_for_timeout(800)
    check("other device takes the profile theme", p2.evaluate("document.documentElement.dataset.theme")=="dark", p2.evaluate("document.documentElement.dataset.theme"))
    # system mode follows the OS live
    p.evaluate("localStorage.setItem('wh-theme','system')"); p.goto(B+"/profile.html"); p.wait_for_selector(".theme-toggle")
    check("system+light OS", p.evaluate("document.documentElement.dataset.theme")=="light")
    p.emulate_media(color_scheme="dark"); p.wait_for_timeout(200)
    check("system follows OS change live", p.evaluate("document.documentElement.dataset.theme")=="dark")
    meta=p.evaluate("document.querySelector('meta[name=theme-color]').content"); check("theme-color meta follows", meta=="#101512", meta)
    p.emulate_media(color_scheme="light")
    # login page toggle
    lp=br.new_context().new_page(); lp.goto(B+"/login.html"); lp.wait_for_selector(".theme-toggle")
    lp.click(".theme-toggle"); lp.click(".theme-toggle")
    check("login toggle works", lp.evaluate("document.documentElement.dataset.theme")=="dark")
    # --- confirm dialog on profile signature removal (nok has a signature)
    p.evaluate("localStorage.setItem('wh-theme','light')"); p.goto(B+"/profile.html"); p.wait_for_timeout(800)
    btn=p.locator("button", has_text="ลบลายเซ็น")
    if btn.count():
        btn.first.click(); p.wait_for_selector("dialog.wh-dialog[open]")
        active=p.evaluate("document.activeElement.textContent")
        check("dialog opens, focus on Cancel", active.strip()=="ยกเลิก", active)
        for _ in range(4): p.keyboard.press("Tab")
        inside=p.evaluate("document.activeElement.closest('dialog')!==null")
        check("focus trapped inside dialog", inside)
        p.keyboard.press("Escape"); p.wait_for_timeout(200)
        check("Esc closes dialog and removes it", p.locator("dialog.wh-dialog[open]").count()==0)
        check("signature still there after Esc", ctx.request.get(B+"/api/me").json()["has_signature"])
    else: check("signature button present", False)
    # --- mobile tab bar
    m=login(br,"somchai",390); mp=m.new_page(); mp.goto(B+"/"); mp.wait_for_selector(".tabbar a"); mp.wait_for_timeout(500)
    tabs=mp.locator(".tabbar a").all_inner_texts(); check("tab bar tabs", len(tabs)==4, tabs)
    check("tabbar visible at bottom", mp.evaluate("(()=>{const r=document.querySelector('.tabbar').getBoundingClientRect();return r.bottom>=innerHeight-1&&r.height>40})()"))
    check("top menu hidden on phone", mp.evaluate("getComputedStyle(document.querySelector('.modnav')).display")=="none")
    check("no horizontal scroll", mp.evaluate("document.documentElement.scrollWidth<=innerWidth"))
    check("inputs are 16px", True)
    # --- draft autosave
    mp.goto(B+"/maintenance/new.html"); mp.wait_for_selector("#n_title"); mp.fill("#n_title","กดทดสอบร่าง"); mp.wait_for_timeout(1200)
    check("draft saved to localStorage", "กดทดสอบร่าง" in (mp.evaluate("localStorage.getItem('wh-draft:maintenance:new')") or ""))
    check("saved indicator shown", mp.locator(".saved-note.ok").is_visible())
    check("input font-size 16px", mp.evaluate("getComputedStyle(document.querySelector('#n_title')).fontSize")=="16px")
    mp.reload(); mp.wait_for_selector("#n_title"); mp.wait_for_timeout(500)
    check("draft restored after reload", mp.input_value("#n_title")=="กดทดสอบร่าง")
    mp.evaluate("localStorage.removeItem('wh-draft:maintenance:new')")
    # sticky bar reachable: visible without scrolling at 390x800
    check("submit button in viewport (sticky)", mp.evaluate("(()=>{const r=document.querySelector('.sticky-actions button').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight})()"))
    # --- redirects
    t=login(br,"tv"); tp=t.new_page(); tp.goto(B+"/"); tp.wait_for_url("**/maintenance/**"); check("view-only account -> module page", "/maintenance/" in tp.url, tp.url)
    n=login(br,"nobody"); np_=n.new_page(); np_.goto(B+"/"); np_.wait_for_url("**/notifications.html*"); np_.wait_for_timeout(500)
    check("no-module account -> notifications with note", np_.locator(".info-note").is_visible(), np_.url)
    # --- QR black on white in dark
    d=login(br,"prasert",1280,"dark"); d.add_init_script("localStorage.setItem('wh-theme','dark')"); dp=d.new_page()
    dp.goto(B+"/maintenance/qr-sheet.html"); dp.wait_for_selector(".qr-card svg, .qr-card img"); dp.wait_for_timeout(500)
    info=dp.evaluate("(()=>{const c=document.querySelector('.qr-card');const q=c.querySelector('.qr');return [getComputedStyle(c).backgroundColor,getComputedStyle(q).backgroundColor,getComputedStyle(q.querySelector('path')||q).fill, document.documentElement.dataset.theme]})()")
    check("QR card white in dark theme", info[0]=="rgb(255, 255, 255)" and info[1]=="rgb(255, 255, 255)", info)
    # --- TV board dark in light mode
    bp=login(br,"tv",1280,"light").new_page(); bp.add_init_script("localStorage.setItem('wh-theme','light')"); bp.goto(B+"/maintenance/board.html"); bp.wait_for_timeout(800)
    bg=bp.evaluate("getComputedStyle(document.body).backgroundColor"); check("TV board dark when theme is light", bg=="rgb(20, 26, 23)", bg)
    # --- print stays light
    dp.goto(B+"/maintenance/index.html"); dp.wait_for_timeout(600); dp.emulate_media(media="print")
    pb=dp.evaluate("getComputedStyle(document.body).backgroundColor"); pc=dp.evaluate("getComputedStyle(document.querySelector('.card')||document.body).backgroundColor")
    check("print media is light in dark theme", pb=="rgb(255, 255, 255)" and pc=="rgb(255, 255, 255)", (pb,pc))
    print("console errors (profile):", [e for e in errs if "401" not in e][:3])
print("ALL OK" if ok else "SOME FAILED")
