"""Lane B source: OpenStreetMap via the free Overpass API. Businesses of a segment type in a country that have a website tag."""
from .common import session, domain
OVERPASS = "https://overpass-api.de/api/interpreter"

def query(cc, tags, limit=400):
    parts = "".join(f'nwr["{k}"="{v}"]["website"](area.a);nwr["{k}"="{v}"]["contact:website"](area.a);' for k, v in tags)
    return f'[out:json][timeout:120];area["ISO3166-1"="{cc}"][admin_level=2]->.a;({parts});out tags center {limit};'

# Overpass refuses browser-like and library User-Agents with 406 (seen 30 Dec); it wants a plain app name with a contact page.
OVERPASS_UA = "bslabs-global-leads/1.0 (+https://webdevdesignz.com)"

def fetch(cc, tags, limit=400, s=None):
    import time
    s = s or session()
    for i in range(3):
        r = s.post(OVERPASS, data={"data": query(cc, tags, limit)}, timeout=180, headers={"User-Agent": OVERPASS_UA})
        if r.status_code in (429, 504) and i < 2: time.sleep(20 * (i + 1)); continue
        r.raise_for_status()
        return parse(r.json(), cc)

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
