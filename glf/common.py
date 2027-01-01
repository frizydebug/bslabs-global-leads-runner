import json, os, re, time, urllib.parse
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "config"
UA = "Mozilla/5.0 (compatible; BSLabsLeadResearch/1.0; public pages only)"
FREE_MAIL = re.compile(r"@(gmail|googlemail|yahoo|ymail|icloud|me|mac|aol|proton|protonmail|gmx|mail\.ru|yandex|zoho)\.", re.I)
SKIP_MAIL = re.compile(r"@(hotmail|outlook|live|msn)\.", re.I)   # engine standing rule: never these
ROLE_JUNK = re.compile(r"^(no-?reply|donotreply|privacy|gdpr|dpo|abuse|postmaster|webmaster|hostmaster|jobs|careers|recruit|hr|rgpd|dpd|lopd|protecciondedatos|privacidad|privacy-?officer)@", re.I)

def load(name):
    return json.loads((CFG / name).read_text())

def domain(s):
    s = (s or "").strip().lower()
    if "@" in s: s = s.split("@")[-1]
    s = re.sub(r"^[a-z]+://", "", s); s = re.sub(r"^www\.", "", s)
    return re.split(r"[/?#:;, ]", s)[0]

def base_domain(d):
    p = d.split(".")
    if len(p) > 2 and len(p[-1]) == 2 and p[-2] in ("co", "com", "org", "net", "gov", "ac", "edu", "gob", "ltd", "plc"):
        return ".".join(p[-3:])
    return ".".join(p[-2:])

def session():
    import requests
    s = requests.Session(); s.headers.update({"User-Agent": UA, "Accept-Language": "en,fr,es,pt,it,nl,de;q=0.8"})
    return s

def polite_get(s, url, timeout=20, tries=2, pause=1.0):
    last = None
    for i in range(tries):
        try:
            r = s.get(url, timeout=timeout, allow_redirects=True, stream=True)
            if r.status_code == 429: r.close(); time.sleep(5 * (i + 1)); continue
            # read at most 1.5 MB of a page, and only pages that are text: a big file or an endless stream once ran
            # the 1 GiB Cloud job out of memory (1 Jan)
            ctype = r.headers.get("Content-Type", "").lower()
            if ctype and not any(x in ctype for x in ("text", "html", "xml", "json")):
                r.close(); r._content = b""; r._content_consumed = True; return r
            body, size = [], 0
            for chunk in r.iter_content(65536):
                body.append(chunk); size += len(chunk)
                if size > 1_500_000: break
            r.close(); r._content = b"".join(body); r._content_consumed = True
            return r
        except Exception as e:  # network errors are data, not crashes
            last = e; time.sleep(pause * (i + 1))
    return None
