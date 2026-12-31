"""Check 5, run by the finder itself (owner, 30 Dec): every address goes through
  a) the GitHub mailbox check (public repo frizydebug/bslabs-mx-check, encrypted batches in private frizydebug/bslabs-mx-data), then
  b) every free checker that has a key, in turn, for anything still unsure.
Only a clear "deliverable" passes; invalid is dropped; catch-all/unknown/errors stay "unsure" and are dropped too.
Always runs in bulk (owner rule). Never prints an address.
Needs env: CHECK_KEY (same key the engine uses), GITHUB_TOKEN or a logged-in gh; optional REOON_API_KEY, MILLIONVERIFIER_API_KEY,
EMAILVERIFYIO_API_KEY, HUNTER_API_KEY, BOUNCELESS_API_KEY."""
import base64, json, os, subprocess, time, uuid, datetime
CODE, DATA = "frizydebug/bslabs-mx-check", "frizydebug/bslabs-mx-data"

def _key():
    k = base64.b64decode(os.environ.get("CHECK_KEY", ""))
    if len(k) != 32: raise RuntimeError("CHECK_KEY missing or wrong length")
    return k

def seal(obj):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = os.urandom(12); ct = AESGCM(_key()).encrypt(iv, json.dumps(obj).encode(), None)   # ct = body + 16-byte tag
    return base64.b64encode(iv + ct[-16:] + ct[:-16]).decode()                           # crypt.mjs layout: iv | tag | body

def open_(text):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    b = base64.b64decode(text.strip()); iv, tag, body = b[:12], b[12:28], b[28:]
    return json.loads(AESGCM(_key()).decrypt(iv, body + tag, None))

def _gh(args, data=None):
    r = subprocess.run(["gh", "api", *args], input=data, capture_output=True, text=True)
    if r.returncode: raise RuntimeError("gh api failed: " + r.stderr[-300:].replace("@", "(at)"))
    return r.stdout

def github_check(emails, minutes=15, wait_min=40):
    if not emails: return {}
    bid = "global-" + datetime.datetime.utcnow().strftime("%Y%m%d%H%M") + "-" + uuid.uuid4().hex[:4]
    body = json.dumps({"message": f"batch {bid}", "content": base64.b64encode(seal(sorted(set(emails))).encode()).decode()})
    _gh(["-X", "PUT", f"repos/{DATA}/contents/batches/{bid}.enc", "--input", "-"], body)
    _gh(["-X", "POST", f"repos/{CODE}/actions/workflows/check.yml/dispatches", "-f", "ref=main", "-f", f"inputs[batch]={bid}",
         "-f", "inputs[shards]=1", "-f", f"inputs[minutes]={minutes}"])
    t0 = time.time()
    while time.time() - t0 < wait_min * 60:
        time.sleep(60)
        try:
            raw = _gh([f"repos/{DATA}/contents/results/{bid}-0.enc", "-H", "Accept: application/vnd.github.raw"])
            return {e.lower(): v for e, v in open_(raw).items()}          # ok | bad | unsure | skipped
        except RuntimeError:
            continue
    return {e: "unsure" for e in emails}

def _get(url, headers=None, method="GET", body=None, timeout=40):
    import requests
    r = requests.request(method, url, headers=headers or {}, json=body, timeout=timeout)
    try: return r.status_code, r.json()
    except ValueError: return r.status_code, {}

def _reoon(e):
    s, b = _get(f"https://emailverifier.reoon.com/api/v1/verify?email={e}&key={os.environ['REOON_API_KEY']}&mode=power")
    st = b.get("status"); ok = st == "safe" or (st == "role_account" and b.get("is_deliverable") is True and b.get("is_catch_all") is not True)
    return "valid" if ok else "invalid" if st in ("invalid", "disabled", "disposable", "spamtrap") else "unsure"
def _mv(e):
    s, b = _get(f"https://api.millionverifier.com/api/v3/?api={os.environ['MILLIONVERIFIER_API_KEY']}&email={e}&timeout=20")
    r = b.get("result"); return "valid" if r == "ok" else "invalid" if r in ("invalid", "disposable") else "unsure"
def _evio(e):
    s, b = _get(f"https://app.emailverify.io/api/v1/validate?key={os.environ['EMAILVERIFYIO_API_KEY']}&email={e}")
    r = b.get("status"); return "valid" if r == "valid" else "invalid" if r == "invalid" else "unsure"
def _hunter(e):
    s, b = _get(f"https://api.hunter.io/v2/email-verifier?email={e}", {"X-API-KEY": os.environ["HUNTER_API_KEY"]})
    r = (b.get("data") or {}).get("status"); return "valid" if r == "valid" else "invalid" if r == "invalid" else "unsure"
FREE = [("reoon", "REOON_API_KEY", _reoon), ("millionverifier", "MILLIONVERIFIER_API_KEY", _mv),
        ("emailverifyio", "EMAILVERIFYIO_API_KEY", _evio), ("hunter", "HUNTER_API_KEY", _hunter)]

def check_all(emails):
    """Returns {email: (verdict, how)} with verdict valid | invalid | unsure. Bulk: one GitHub batch, then free checkers on what is left."""
    out = {}
    try: gh = github_check(emails)
    except Exception as ex: gh = {}; print("github check not run:", str(ex)[:120])
    left = []
    for e in emails:
        v = gh.get(e.lower())
        if v == "ok": out[e] = ("valid", "GitHub mailbox check")
        elif v == "bad": out[e] = ("invalid", "GitHub mailbox check")
        else: left.append(e)
    for name, env, fn in FREE:
        if not left or not os.environ.get(env): continue
        still, fails = [], 0
        for e in left:
            try: v = fn(e)
            except Exception: v = "unsure"; fails += 1
            if v == "unsure": still.append(e)
            else: out[e] = (v, name)
            if fails >= 5: still += left[left.index(e) + 1:]; break
        left = still
    for e in left: out[e] = ("unsure", "no checker gave a clear answer")
    return out
