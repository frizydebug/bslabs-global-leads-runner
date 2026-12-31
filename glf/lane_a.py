"""Lane A: buyers asking now. Public posts from the last 14 days where someone asks for an AI agent, chatbot,
automation, website, app or design work. Sources are public JSON/RSS feeds only (no login)."""
import datetime, re, html as htmlmod
from .common import polite_get
from .common import session as _s
import xml.etree.ElementTree as ET
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ASK = re.compile(r"(looking for|need(ed)?|hiring|seeking|want(ed)?|recherche|cherche|busco|buscamos|necesito|procuro|precisamos|cerco|cerchiamo|zoek|suche|wir suchen)", re.I)
WHAT = {"AI agent": r"ai agent|agente (de )?ia|agent ia|ki-agent|voice agent|ai receptionist|ai assistant|lead follow|chatbot|whatsapp bot|n8n|make\.com|zapier|automation|automati",
        "website": r"website|web ?site|site web|sitio web|página web|sito web|webdesign|wordpress|webflow|framer|shopify|landing page|redesign",
        "app/MVP": r"\bapp\b|mvp|saas|mobile app|aplicaci[oó]n|aplicativo|applicazione",
        "design": r"ux|ui design|logo|brand identity|branding|figma"}
BLOCK = re.compile(r"(on[- ]site|onsite|must (live|be based) in|local candidates only|us[- ]based only|w-?2|full[- ]time employee|equity only|unpaid|rev(enue)?[- ]share)", re.I)
PAGES = {"AI agent": "https://webdevdesignz.com/ai-agents", "website": "https://webdevdesignz.com/website-redesign",
         "app/MVP": "https://webdevdesignz.com/mvp-development", "design": "https://webdevdesignz.com/ux-ui-design"}
DISCOURSE = ["https://community.n8n.io/c/jobs/12.json", "https://community.make.com/c/hire-a-pro/43.json"]
FEEDS = ["https://jobs.wordpress.net/feed/", "https://www.reddit.com/r/forhire/new.json?limit=100", "https://www.reddit.com/r/slavelabour/new.json?limit=50"]

def classify(text):
    for k, rx in WHAT.items():
        if re.search(rx, text, re.I): return k
    return None

def keep(title, body, posted, since):
    t = f"{title} {body}"
    if posted < since: return None
    if not ASK.search(t) or BLOCK.search(t): return None
    if re.search(r"\[for hire\]|\bfor hire\b", title, re.I): return None
    return classify(t)

def from_discourse(url, since, s):
    r = polite_get(s, url)
    if r is None or r.status_code != 200: return []
    out = []
    base = url.split("/c/")[0]
    for t in r.json().get("topic_list", {}).get("topics", []):
        posted = datetime.datetime.fromisoformat(t["created_at"].replace("Z", "+00:00")).date()
        seg = keep(t.get("title", ""), t.get("excerpt", "") or "", posted, since)
        if seg: out.append({"lane": "A", "source_url": f"{base}/t/{t['slug']}/{t['id']}", "post_date": str(posted), "title": t["title"], "segment": seg,
                            "service_page_url": PAGES[seg], "how_to_respond": "Reply on the thread or message the poster on the forum"})
    return out

def from_reddit(url, since, s):
    r = polite_get(s, url)
    if r is None or r.status_code != 200: return []
    out = []
    for c in r.json().get("data", {}).get("children", []):
        d = c["data"]; posted = datetime.datetime.utcfromtimestamp(d["created_utc"]).date()
        if not re.search(r"\[hiring\]|\[task\]", d.get("title", ""), re.I): continue
        seg = keep(d["title"], d.get("selftext", ""), posted, since)
        if seg:
            em = EMAIL.findall(d.get("selftext", ""))
            out.append({"lane": "A", "source_url": "https://www.reddit.com" + d["permalink"], "post_date": str(posted), "title": d["title"], "segment": seg,
                        "contact_name": "u/" + d.get("author", ""), "email": em[0].lower() if em else "", "service_page_url": PAGES[seg],
                        "how_to_respond": f"Email {em[0]}" if em else "Reddit message to the poster"})
    return out

def from_rss(url, since, s):
    r = polite_get(s, url)
    if r is None or r.status_code != 200: return []
    out = []
    root = ET.fromstring(r.content)
    for it in root.iter("item"):
        title = it.findtext("title") or ""; body = htmlmod.unescape(re.sub("<[^>]+>", " ", it.findtext("description") or ""))
        try: posted = datetime.datetime.strptime((it.findtext("pubDate") or "")[:16], "%a, %d %b %Y").date()
        except ValueError: continue
        seg = keep(title, body, posted, since)
        if seg:
            em = EMAIL.findall(body)
            out.append({"lane": "A", "source_url": it.findtext("link"), "post_date": str(posted), "title": title, "segment": seg, "email": em[0].lower() if em else "",
                        "service_page_url": PAGES[seg], "how_to_respond": f"Email {em[0]}" if em else "Apply on the job board"})
    return out

def collect(days=14, s=None):
    s = s or _s(); since = datetime.date.today() - datetime.timedelta(days=days); out = []
    for u in DISCOURSE: out += from_discourse(u, since, s)
    for u in FEEDS: out += (from_reddit if "reddit" in u else from_rss)(u, since, s)
    return out
