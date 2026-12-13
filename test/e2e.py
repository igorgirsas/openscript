import json, re, sys, time, urllib.request
from playwright.sync_api import sync_playwright

C = "0x5FbDB2315678afecb367f032d93F642f64180aa3"
RPC = "http://127.0.0.1:8545"
def rpc(method, params=[]):
    r = urllib.request.Request(RPC, json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode(), {"Content-Type":"application/json"})
    return json.load(urllib.request.urlopen(r))
accts = rpc("eth_accounts")["result"]
PAULA, IGOR, PHNY, PHNJ, PATIENT, CARE = accts[:6]
html = open("app/index.html").read()
LIB = {"ethers": "node_modules/ethers/dist/ethers.umd.min.js", "qrcode-generator": "node_modules/qrcode-generator/qrcode.js", "html5-qrcode": "node_modules/html5-qrcode/html5-qrcode.min.js"}

MOCK = """
window.__acct = null;
window.ethereum = {
  isMetaMask: true, _l: {},
  on(ev, fn) { (this._l[ev] = this._l[ev] || []).push(fn); },
  async request({ method, params }) {
    if (method === 'eth_requestAccounts' || method === 'eth_accounts') return [window.__acct];
    if (method === 'wallet_switchEthereumChain' || method === 'wallet_addEthereumChain') return null;
    if (method === 'eth_chainId') return '0xa4b1';
    if (method === 'net_version') return '42161';
    if (method === 'eth_sendTransaction') params = [{ ...params[0], from: window.__acct }];
    const r = await fetch('http://rpc.local/', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }) });
    const j = await r.json();
    if (j.error) { const e = new Error(j.error.message); e.code = j.error.code; e.data = j.error.data; throw e; }
    return j.result;
  }
};
"""
fails = []
def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond: fails.append(label)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context()
    def route(r):
        u = r.request.url
        for k, f in LIB.items():
            if "cdn.jsdelivr.net" in u and k in u:
                return r.fulfill(path=f, content_type="application/javascript")
        if "arb1.arbitrum.io" in u or u.startswith("http://rpc.local"):
            resp = urllib.request.urlopen(urllib.request.Request(RPC, r.request.post_data.encode(), {"Content-Type":"application/json"}))
            return r.fulfill(body=resp.read(), content_type="application/json", headers={"Access-Control-Allow-Origin":"*"})
        if u.startswith("http://app.local/mmsdk.js"):
            return r.fulfill(path="app/mmsdk.js", content_type="application/javascript")
        if u.startswith("http://app.local/"):
            return r.fulfill(body=html, content_type="text/html")
        return r.continue_()
    ctx.route("**/*", route)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    page.add_init_script(MOCK)
    page.goto(f"http://app.local/index.html?contract={C}")

    def as_(acct):
        page.evaluate(f"window.__acct = '{acct}'")
        page.evaluate("connect()")
        page.wait_for_timeout(800)
    def tab(t): page.evaluate(f"goTab('{t}')"); page.wait_for_timeout(700)
    def wait_msg(sel, timeout=15000):
        page.wait_for_function(f"() => {{ const m=document.querySelector('{sel}'); return m && /ok|err/.test(m.className) }}", timeout=timeout)
        return page.eval_on_selector(sel, "e => [e.className, e.textContent]")

    # Admin registers doctors + pharmacies
    as_(PAULA); tab("admin")
    for addr, name, code in [(PAULA, "Paula Lopes Zoza Guiro Pacheco", "V9C5SE"), (IGOR, "Igor Tavares Girsas", "R4T9WD")]:
        page.fill("#aDocAddr", addr); page.fill("#aDocName", name); page.fill("#aDocState", "NY"); page.fill("#aDocCode", code)
        page.evaluate("hide('docMsg')"); page.click("#addDocBtn"); m = wait_msg("#docMsg")
        check("ok" in m[0], f"admin registers {name}: {m[1][:60]}")
    for addr, name, st in [(PHNY, "Pharmacy NY", "NY"), (PHNJ, "Pharmacy NJ", "NJ")]:
        page.fill("#aPhAddr", addr); page.fill("#aPhName", name); page.fill("#aPhState", st)
        page.evaluate("hide('phMsg')"); page.click("#addPhBtn"); m = wait_msg("#phMsg")
        check("ok" in m[0], f"admin registers {name}")
    page.wait_for_timeout(800)
    check(page.locator("#docTable tr").count() == 3, "doctor table shows 2 doctors")
    check("Admin" in page.inner_text("#who"), "header shows Admin role")

    # Doctor issues 2 meds (wrong code first)
    as_(IGOR); tab("doctor")
    page.fill("#dPatientName", "Jane Doe"); page.fill("#dPatient", PATIENT)
    page.click("#addMedBtn"); page.fill("#medSearch", "xan"); page.wait_for_timeout(300)
    check("Alprazolam" in page.inner_text("#acList"), "autocomplete finds Alprazolam (Xanax) by brand")
    page.keyboard.press("Enter"); page.wait_for_timeout(300)
    check("C-IV" in page.inner_text("#medEditor"), "controlled badge shown")
    page.click("#medEditor .chip:has-text('1 mg')")
    page.click("#medEditor .field:has-text('Refills') .chip:has-text('2')")
    page.click("#medEditor button:has-text('Add to prescription')"); page.wait_for_timeout(300)
    check("Alprazolam 1 mg" in page.inner_text("#medList"), "first med added")
    page.click("#addMedBtn"); page.fill("#medSearch", "Concerta"); page.wait_for_timeout(300); page.keyboard.press("Enter"); page.wait_for_timeout(300)
    refill_chips = page.locator("#medEditor .field:has-text('Refills') .chip").count()
    check(refill_chips == 1, "Schedule II allows only 0 refills")
    page.click("#medEditor button:has-text('Add to prescription')"); page.wait_for_timeout(300)
    check("Sign and issue 2 prescriptions" in page.inner_text("#issueBtn"), "button shows 2 prescriptions")
    page.check("#dDemo")
    page.fill("#dCode", "V9C5SE"); page.click("#issueBtn"); m = wait_msg("#issueMsg")
    check("err" in m[0] and "Wrong doctor code" in m[1], f"wrong code rejected: {m[1][:80]}")
    page.fill("#dCode", "r4t9wd"); page.evaluate("hide('issueMsg')"); page.click("#issueBtn"); m = wait_msg("#issueMsg", 30000)
    check("ok" in m[0] and "#1" in m[1] and "#2" in m[1], f"doctor issues #1 and #2: {m[1][:80]}")
    link = page.input_value("#issueResult textarea")
    check("#rx=" in link, "patient link generated")
    page.screenshot(path="/tmp/shot_doctor.png", full_page=True)

    # Patient opens link in a fresh context (different device)
    ctx2 = b.new_context(); ctx2.route("**/*", route)
    pp = ctx2.new_page(); pp.on("pageerror", lambda e: errors.append(str(e))); pp.add_init_script(MOCK)
    pp.goto(link)
    pp.wait_for_timeout(800)
    check("2 prescriptions added" in pp.inner_text("#importMsg"), "patient link auto-imports both")
    pp.evaluate(f"window.__acct = '{PATIENT}'"); pp.evaluate("connect()"); pp.wait_for_timeout(1500)
    txt = pp.inner_text("#patientList"); print("DEBUG patient:", txt[:300].replace("\n"," | "))
    check("Alprazolam 1 mg" in txt and "Methylphenidate ER" in txt and "90 / 90" in txt, "patient sees both rx, alprazolam 90/90")
    pp.click("#rx-1 button:has-text('Show pickup QR')"); pp.wait_for_timeout(1500)
    check(pp.locator("#pickup-1 svg").count() == 1, "pickup QR rendered")
    payload = pp.input_value("#pickup-1 textarea")
    pp.locator("#pickup-1 svg").screenshot(path="/tmp/qr.png")
    pp.screenshot(path="/tmp/shot_patient.png", full_page=True)

    # Pharmacy NY dispenses 15
    as_(PHNY); tab("pharmacy")
    page.set_input_files("#scanFile", "/tmp/qr.png"); page.wait_for_function("() => document.getElementById('pickupText').value.length > 100", timeout=15000); page.wait_for_timeout(1500)
    check(page.input_value("#pickupText") == payload, "QR image decodes to the exact pickup code")
    v = page.inner_text(".verify")
    check("match the doctor" in v and "Signed by the patient" in v and "licensed and active" in v, "pharmacy verifies authenticity, signer, doctor")
    page.fill("#pQty", "15"); page.click("#dispenseBtn"); m = wait_msg("#pharmMsg")
    check("ok" in m[0] and "Dispensed 15" in m[1], f"NY dispenses 15: {m[1][:60]}")
    check("75 / 90" in page.inner_text("#pharmResult"), "pharmacy screen refreshes balance to 75/90")
    page.screenshot(path="/tmp/shot_pharmacy.png", full_page=True)

    # Same QR at NJ -> reused
    as_(PHNJ); tab("pharmacy")
    page.fill("#pickupText", payload); page.click("#readPickupBtn"); page.wait_for_timeout(1500)
    page.fill("#pQty", "5"); page.evaluate("document.getElementById('dispenseBtn').disabled=false"); page.click("#dispenseBtn"); m = wait_msg("#pharmMsg")
    check("err" in m[0] and "already used" in m[1], f"reused QR rejected: {m[1][:60]}")

    # New QR, NJ dispenses remaining 15
    pp.click("#rx-1 button:has-text('Show pickup QR')"); pp.wait_for_timeout(1500)
    payload2 = pp.input_value("#pickup-1 textarea")
    page.fill("#pickupText", payload2); page.click("#readPickupBtn"); page.wait_for_timeout(1500)
    check(page.input_value("#pQty") == "15", "pharmacy pre-fills available 15")
    page.click("#dispenseBtn"); m = wait_msg("#pharmMsg")
    check("ok" in m[0], "NJ dispenses 15 (cross-state partial fill)")

    # Early refill blocked
    pp.evaluate("renderPatient()"); pp.wait_for_timeout(1500)
    check(pp.locator("#rx-1 button:has-text('Show pickup QR')").is_disabled(), "patient QR disabled when nothing available")
    rpc("evm_increaseTime", [125]); rpc("evm_mine")
    pp.evaluate("renderPatient()"); pp.wait_for_timeout(1500)
    check(not pp.locator("#rx-1 button:has-text('Show pickup QR')").is_disabled(), "QR enabled again after refill period (2 min)")

    # Tampered doc
    d = json.loads(page.evaluate(f"JSON.stringify(dec('{payload2}'))")); d["doc"]["strength"] = "2 mg"
    bad = page.evaluate(f"enc({json.dumps(d)})")
    page.fill("#pickupText", bad); page.click("#readPickupBtn"); page.wait_for_timeout(1500)
    check("do NOT match" in page.inner_text(".verify") and page.locator("#dispenseBtn").is_disabled(), "tampered dose detected, dispense disabled")

    # Doctor revokes -> audit
    as_(IGOR); tab("doctor"); page.wait_for_timeout(1500)
    page.click("#doctorList button:has-text('Revoke')"); page.wait_for_timeout(2500)
    check("Revoked" in page.inner_text("#doctorList"), "doctor revokes")
    tab("audit"); page.fill("#auditId", "1"); page.click("#auditBtn"); page.wait_for_timeout(2500)
    a = page.inner_text("#auditOut"); print("DEBUG audit:", a[:400].replace("\n"," | "))
    check("dispensed at Pharmacy NY" in a and "dispensed at Pharmacy NJ" in a, "public audit shows full history")
    page.screenshot(path="/tmp/shot_audit.png", full_page=True)

    check(not errors, f"no JS errors {errors}")
    b.close()
print(f"\n{len(fails)} failures")
