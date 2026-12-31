"""Named directors from free official registries (used when a company site names nobody).
FR: recherche-entreprises.api.gouv.fr (no key). NO: data.brreg.no roles (no key). GB: Companies House (free key in env CH_API_KEY)."""
import os
from .common import session

def fr_directors(name, city="", s=None):
    s = s or session()
    r = s.get("https://recherche-entreprises.api.gouv.fr/search", params={"q": f"{name} {city}".strip(), "per_page": 3}, timeout=30)
    if r.status_code != 200: return []
    out = []
    for res in r.json().get("results", [])[:1]:
        for d in res.get("dirigeants", []):
            if d.get("type_dirigeant") == "personne physique":
                out.append({"name": f"{d.get('prenoms','').split(' ')[0].title()} {d.get('nom','').title()}".strip(), "role": d.get("qualite", "Dirigeant"),
                            "source": f"https://annuaire-entreprises.data.gouv.fr/entreprise/{res.get('siren')}"})
    return out

def gb_directors(name, s=None):
    key = os.environ.get("CH_API_KEY")
    if not key: return []
    s = s or session()
    r = s.get("https://api.company-information.service.gov.uk/search/companies", params={"q": name, "items_per_page": 1}, auth=(key, ""), timeout=30)
    if r.status_code != 200 or not r.json().get("items"): return []
    num = r.json()["items"][0]["company_number"]
    o = s.get(f"https://api.company-information.service.gov.uk/company/{num}/officers", auth=(key, ""), timeout=30)
    if o.status_code != 200: return []
    out = []
    for it in o.json().get("items", []):
        if it.get("resigned_on") or it.get("officer_role") not in ("director", "llp-designated-member", "llp-member"): continue
        last, _, first = it.get("name", "").partition(", ")
        out.append({"name": f"{first.split(' ')[0].title()} {last.title()}".strip(), "role": it["officer_role"].replace("-", " ").title(),
                    "source": f"https://find-and-update.company-information.service.gov.uk/company/{num}/officers"})
    return out[:2]

def no_directors(orgnr, s=None):
    s = s or session()
    r = s.get(f"https://data.brreg.no/enhetsregisteret/api/enheter/{orgnr}/roller", timeout=30)
    if r.status_code != 200: return []
    out = []
    for g in r.json().get("rollegrupper", []):
        for ro in g.get("roller", []):
            p = ro.get("person", {}).get("navn", {})
            if p and ro.get("type", {}).get("kode") in ("DAGL", "LEDE"):
                out.append({"name": f"{p.get('fornavn','')} {p.get('etternavn','')}".strip(), "role": ro["type"].get("beskrivelse", ""), "source": f"https://w2.brreg.no/enhet/sok/detalj.jsp?orgnr={orgnr}"})
    return out[:2]

LOOKUP = {"FR": lambda c, s=None: fr_directors(c["company"], c.get("city", ""), s), "GB": lambda c, s=None: gb_directors(c["company"], s)}
