import json, sys, datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from glf import site, osm, lane_a, verify, dedupe
F = Path(__file__).parent / "fixtures"

def test_site_parsing():
    html = (F / "clinic_contact.html").read_text()
    soup, text = site._text(html)
    em = site.emails_from(html, text, "smiledental.example")
    assert [e["email"] for e in em] == ["info@smiledental.example"], em
    ppl = site.people_from(text)
    assert ppl and ppl[0]["name"] == "Sarah Thompson" and "principal" in ppl[0]["role"].lower(), ppl
    sg = site.signs(html, text, "http://smiledental.example/contact")
    kinds = " | ".join(x[1] for x in sg["signs"])
    for w in ["Reply promise", "Phone or answering", "Hiring", "WhatsApp", "Copyright year 2019", "No HTTPS", "Outdated CMS"]:
        assert w in kinds, (w, kinds)

def test_osm_parse_drops_chains():
    js = {"elements": [{"type": "node", "id": 1, "tags": {"name": "Indie Dental", "website": "indiedental.ie", "addr:city": "Cork"}},
                       {"type": "node", "id": 2, "tags": {"name": "Big Chain", "website": "https://chain.com", "brand": "Chain"}},
                       {"type": "node", "id": 3, "tags": {"name": "Indie Dental 2", "website": "https://www.indiedental.ie/x"}}]}
    out = osm.parse(js, "IE")
    assert len(out) == 1 and out[0]["website"] == "https://indiedental.ie" and out[0]["city"] == "Cork"

def test_lane_a_filter():
    since = datetime.date(2026, 12, 16)
    assert lane_a.keep("[Hiring] Looking for someone to build an AI agent for lead follow up", "", datetime.date(2026, 12, 20), since) == "AI agent"
    assert lane_a.keep("Need a website redesign", "must be US-based only", datetime.date(2026, 12, 20), since) is None
    assert lane_a.keep("Need a website redesign", "", datetime.date(2026, 12, 1), since) is None
    assert lane_a.keep("Busco desarrollador para sitio web", "", datetime.date(2026, 12, 28), since) == "website"

def test_precheck():
    assert verify.precheck("a@hotmail.com")[0] == "bad"
    assert verify.precheck("noreply@x.com")[0] == "bad"
    assert verify.precheck("dr.x@gmail.com") == ("pending", "free-mail address")

def test_dedupe(tmp_path):
    (tmp_path / "known_domains.txt").write_text("acme.co.uk\n"); (tmp_path / "known_emails.txt").write_text("bob@other.com\n")
    k = dedupe.Known(tmp_path)
    assert k.hit("https://www.acme.co.uk/contact") and k.hit("", "bob@other.com") and not k.hit("https://new.com")

def test_dedupe_hashes(tmp_path=None):
    import hashlib, tempfile
    tmp_path = Path(tempfile.mkdtemp())
    (tmp_path / "engine_hashes.txt").write_text(hashlib.sha256(b"dubaiclinic.ae").hexdigest() + "\n")
    assert dedupe.Known(tmp_path).hit("https://www.dubaiclinic.ae")

if __name__ == "__main__":
    import tempfile
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(Path(tempfile.mkdtemp())) if n == "test_dedupe" else f(); print("ok", n)
