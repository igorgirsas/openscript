import json, urllib.request, glob, os, shutil
from playwright.sync_api import sync_playwright

C = "0x5FbDB2315678afecb367f032d93F642f64180aa3"
RPC = "http://127.0.0.1:8545"
def rpc(method, params=[]):
    r = urllib.request.Request(RPC, json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode(), {"Content-Type":"application/json"})
    return json.load(urllib.request.urlopen(r))
accts = rpc("eth_accounts")["result"]
ADMIN, IGOR, MENDEL = accts[0], accts[1], accts[3]
html = open("app/index.html").read()
LIB = {"ethers": "node_modules/ethers/dist/ethers.umd.min.js", "qrcode-generator": "node_modules/qrcode-generator/qrcode.js", "html5-qrcode": "node_modules/html5-qrcode/html5-qrcode.min.js"}
MOCK = open("test/e2e.py").read().split('MOCK = """')[1].split('"""')[0]

def route(r):
    u = r.request.url
    if "arb1.arbitrum.io" in u or u.startswith("http://rpc.local"):
        req = urllib.request.Request(RPC, r.request.post_data.encode(), {"Content-Type": "application/json"})
        return r.fulfill(body=urllib.request.urlopen(req).read(), content_type="application/json", headers={"Access-Control-Allow-Origin": "*"})
    for k, f in LIB.items():
        if "cdn.jsdelivr.net" in u and k in u: return r.fulfill(path=f, content_type="application/javascript")
    if u.endswith("/mmsdk.js"): return r.fulfill(path="app/mmsdk.js", content_type="application/javascript")
    if u.startswith("http://app.local/"): return r.fulfill(body=html, content_type="text/html")
    if u.startswith("https://fonts."): return r.continue_()
    return r.abort()

CAPTION = """(t) => { let c=document.getElementById('__cap'); if(!c){c=document.createElement('div');c.id='__cap';
 c.style.cssText='position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:#141414;color:#fff;font:600 22px Arial;padding:14px 26px;border-radius:30px;z-index:99999;box-shadow:0 6px 24px rgba(0,0,0,.25)';
 document.body.appendChild(c);} c.innerHTML=t; c.style.display=t?'block':'none'; }"""

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    # setup (not recorded): register Igor as doctor and Mendel as pharmacy
    s = b.new_context(); s.route("**/*", route); sp = s.new_page(); sp.on("dialog", lambda d: d.accept()); sp.add_init_script(MOCK)
    sp.goto(f"http://app.local/index.html?contract={C}")
    sp.evaluate(f"window.__acct='{ADMIN}'"); sp.evaluate("connect()"); sp.wait_for_timeout(800); sp.evaluate("goTab('admin')")
    sp.fill("#aDocAddr", IGOR); sp.fill("#aDocName", "Igor Tavares Girsas"); sp.fill("#aDocState", "NY"); sp.fill("#aDocCode", "R4T9WD")
    sp.click("#addDocBtn"); sp.wait_for_function("() => /ok/.test(document.getElementById('docMsg').className)")
    sp.fill("#aPhAddr", MENDEL); sp.fill("#aPhName", "Mendel Pharmacy"); sp.fill("#aPhState", "NJ")
    sp.click("#addPhBtn"); sp.wait_for_function("() => /ok/.test(document.getElementById('phMsg').className)")
    s.close()

    ctx = b.new_context(viewport={"width": 1280, "height": 800}, record_video_dir="/tmp/vid", record_video_size={"width": 1280, "height": 800})
    ctx.route("**/*", route)
    pg = ctx.new_page(); pg.on("dialog", lambda d: d.accept()); pg.add_init_script(MOCK)
    def cap(t): pg.evaluate(CAPTION, t)
    def wait(ms): pg.wait_for_timeout(ms)
    def scroll_to(sel): pg.locator(sel).scroll_into_view_if_needed(); wait(500)

    pg.goto(f"http://app.local/index.html?contract={C}"); wait(800)
    cap("1 · Dr. Igor writes a prescription"); wait(1800)
    pg.evaluate(f"window.__acct='{IGOR}'"); pg.click("#connectBtn"); wait(1500)
    pg.click("#dPatientName"); pg.type("#dPatientName", "Igor Tavares Girsas", delay=45)
    pg.fill("#dDob", "1990-05-22"); wait(300)
    pg.click("#dPatient"); pg.type("#dPatient", IGOR, delay=12); wait(500)
    pg.click("#addMedBtn"); pg.type("#medSearch", "Xanax", delay=90); wait(900)
    pg.keyboard.press("Enter"); wait(900)
    scroll_to("#medEditor .field:has-text('Refills')")
    pg.click("#medEditor .field:has-text('Refills') .chip:has-text('2')"); wait(700)
    pg.click("#medEditor button:has-text('Add to prescription')"); wait(900)
    scroll_to("#dCode"); pg.check("#dDemo"); pg.click("#dCode"); pg.type("#dCode", "R4T9WD", delay=110); wait(500)
    cap("Signed with the doctor’s wallet and code"); pg.click("#issueBtn")
    try: pg.wait_for_function("() => /ok/.test(document.getElementById('issueMsg').className)", timeout=30000)
    except Exception:
        print("ISSUE:", pg.inner_text("#issueMsg"), "| MEDS:", pg.inner_text("#medList")); pg.screenshot(path="/tmp/rec_fail.png", full_page=True); raise
    scroll_to("#issueResult"); cap("On-chain in about a second. Only a hash, no health data"); wait(3000)
    link = pg.input_value("#issueResult textarea")

    cap("2 · The patient opens it on their phone"); wait(1500)
    pg.goto(link); wait(1200)
    pg.evaluate(f"window.__acct='{IGOR}'"); pg.evaluate("connect()"); wait(1500)
    pg.evaluate("goTab('patient')"); wait(1500)
    cap("The prescription lives in the patient’s wallet"); wait(2500)
    pg.click("#rx-1 button:has-text('Show pickup QR')"); wait(1500)
    scroll_to("#pickup-1 svg"); cap("One-time pickup QR, signed by the patient, valid 5 minutes"); wait(3000)
    pg.locator("#pickup-1 svg").screenshot(path="/tmp/rec_qr.png")

    cap("3 · Mendel’s pharmacy in New Jersey scans it"); wait(1500)
    pg.evaluate(f"window.__acct='{MENDEL}'"); pg.evaluate("connect()"); wait(1200)
    pg.evaluate("goTab('pharmacy')"); wait(1200)
    pg.set_input_files("#scanFile", "/tmp/rec_qr.png")
    pg.wait_for_function("() => document.getElementById('pickupText').value.length > 100", timeout=15000); wait(2000)
    scroll_to(".verify"); cap("Four checks pass, straight from the contract"); wait(3500)
    cap("Only half in stock, so Mendel dispenses 15 of 30")
    pg.fill("#pQty", ""); pg.click("#pQty"); pg.type("#pQty", "15", delay=200); wait(800)
    pg.click("#dispenseBtn")
    pg.wait_for_function("() => /ok|err/.test(document.getElementById('pharmMsg').className)", timeout=30000)
    scroll_to("#pharmMsg"); wait(1200)
    cap("Dispensed. Every pharmacy now sees 75 of 90 left"); wait(3500)

    cap("Back on the patient’s phone"); pg.evaluate(f"window.__acct='{IGOR}'"); pg.evaluate("connect()"); wait(800)
    pg.evaluate("goTab('patient')"); wait(1800); pg.evaluate("window.scrollTo(0,0)"); wait(800)
    cap("15 left in this fill, ready at any other pharmacy"); wait(3500)
    cap("<b>OpenScript</b> · the prescription belongs to the patient"); wait(3000)
    vpath = pg.video.path()
    ctx.close(); b.close()
    shutil.copy(vpath, "/home/claude/openscript/demo_raw.webm")
    print("ok", vpath)
