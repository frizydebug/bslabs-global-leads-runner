"""Lane B source: OpenStreetMap via the free Overpass API. Businesses of a segment type in a country that have a website tag."""
from .common import session, domain
OVERPASS = "https://overpass-api.de/api/interpreter"

def query(cc, tags, limit=400):
    parts = "".join(f'nwr["{k}"="{v}"]["website"](area.a);nwr["{k}"="{v}"]["contact:website"](area.a);' for k, v in tags)
    return f'[out:json][timeout:60];area["ISO3166-1"="{cc}"][admin_level=2]->.a;({parts});out tags center {limit};'

# Overpass refuses browser-like and library User-Agents with 406 (seen 30 Dec); it wants a plain app name with a contact page.
OVERPASS_UA = "bslabs-global-leads/1.0 (+https://webdevdesignz.com)"

MIRRORS = [OVERPASS, "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"]

_LAST, GAP = 0.0, 20.0

def fetch(cc, tags, limit=400, s=None, budget=None):
    """Free public map servers: back off when busy (429/504), then try another free mirror. budget (seconds) caps the whole
    lookup, so one slow country can't use up the day's time (1 Jan test: big-country lookups ate 35 minutes)."""
    import time
    s = s or session(); last = None; end = time.time() + budget if budget else float("inf")
    global _LAST
    wait = _LAST + GAP - time.time()          # polite pacing: at most one map query every GAP seconds per machine
    if wait > 0: time.sleep(min(wait, max(0, end - time.time() - 10)))
    _LAST = time.time()
    for url in MIRRORS:
        for i in range(2):
            left = end - time.time()
            if left < 10: raise last or TimeoutError("map lookup budget used")
            try:
                r = s.post(url, data={"data": query(cc, tags, limit)}, timeout=min(100, left), headers={"User-Agent": OVERPASS_UA})
            except Exception as e:
                last = e; time.sleep(min(10, max(0, end - time.time()))); continue
            if r.status_code in (429, 502, 503, 504):
                last = Exception(f"{r.status_code} busy"); time.sleep(min(15 * (i + 1), max(0, end - time.time()))); continue
            r.raise_for_status()
            return parse(r.json(), cc)
    raise last or Exception("map servers unavailable")

def parse(js, cc):
    out, seen = [], set()
    for e in js.get("elements", []):
        t = e.get("tags", {})
        site = t.get("website") or t.get("contact:website") or ""
        d = domain(site)
        if not d or d in seen: continue
        seen.add(d)
        if t.get("brand") or t.get("brand:wikidata"):   # chains / franchises out
            continue
        out.append({"company": t.get("name", ""), "website": site if site.startswith("http") else "https://" + site, "domain": d,
                    "country_code": cc, "city": t.get("addr:city", ""), "osm_email": (t.get("email") or t.get("contact:email") or "").split(";")[0].strip(),
                    "source_url": f"https://www.openstreetmap.org/{e.get('type')}/{e.get('id')}"})
    return out
