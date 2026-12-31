"""Reads a company's own public pages (home, contact, team, legal notice) and pulls out:
printed emails, named decision makers, and signs that they need an AI agent or a new site.
Read-only: never submits a form or sends an enquiry."""
import re, datetime, urllib.parse
from bs4 import BeautifulSoup
try:
    import lxml  # noqa: F401  about 3-5x less CPU per page than the built-in parser, so more sites fit in the free tier
    PARSER = "lxml"
except ImportError:
    PARSER = "html.parser"
from .names import is_person_name
from .common import polite_get, domain, base_domain, SKIP_MAIL, ROLE_JUNK, FREE_MAIL

PARKED = re.compile(r"(domain (is )?for sale|this domain (may be|is) (for sale|parked)|buy this domain|account suspended)")
PAGE_WORDS = ["contact", "kontakt", "contacto", "contatti", "contato", "contactez", "team", "equipe", "équipe", "equipo", "equipa", "about", "over-ons",
              "chi-siamo", "quienes-somos", "sobre", "a-propos", "who-we-are", "our-people", "staff", "mentions-legales", "aviso-legal", "impressum",
              "note-legali", "colofon", "legal", "imprint"]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CHAT = {"intercom": "intercom", "tawk.to": "tawk", "crisp.chat": "crisp", "drift.com": "drift", "livechatinc": "livechat", "zopim": "zendesk", "zdassets": "zendesk",
        "tidio": "tidio", "js.hs-scripts": "hubspot", "hubspot.com/conversations": "hubspot", "olark": "olark", "smartsupp": "smartsupp", "freshchat": "freshchat",
        "botpress": "botpress", "voiceflow": "voiceflow", "chatbase": "chatbase", "landbot": "landbot", "manychat": "manychat", "podium": "podium", "birdeye": "birdeye"}
BOOKING = {"calendly": "calendly", "doctolib": "doctolib", "dentally": "dentally", "setmore": "setmore", "simplybook": "simplybook", "booksy": "booksy",
           "fresha": "fresha", "opentable": "opentable", "thefork": "thefork", "resdiary": "resdiary", "cloudbeds": "cloudbeds", "siteminder": "siteminder",
           "mews.com": "mews", "acuityscheduling": "acuity", "squareup.com/appointments": "square", "zocdoc": "zocdoc", "nexhealth": "nexhealth",
           "localmed": "localmed", "hotdoc": "hotdoc", "healthengine": "healthengine", "doctoralia": "doctoralia", "miodottore": "miodottore",
           "clinicminds": "clinicminds", "cliniko": "cliniko", "jane.app": "jane", "phorest": "phorest", "treatwell": "treatwell", "booking.com": "booking.com",
           "idental": "idental", "book now": None}
SLOW_REPLY = re.compile(r"(within|in) (24|48|72|1|2|3) ?(-|to)? ?(\d+ )?(hours?|business days?|working days?)|as soon as possible|we will get back to you|"
                        r"we'll be in touch|sous (24|48|72) ?h|dans les (24|48) ?h|nous vous recontacterons|le rappellerons|en (24|48|72) horas|"
                        r"le contactaremos|nos pondremos en contacto|entro (24|48) ore|ti ricontatteremo|appena possibile|binnen (24|48) uur|"
                        r"entraremos em contato|em até (24|48) horas|retornaremos|responder[áa]? (em|en) breve", re.I)
PHONE_ONLY = re.compile(r"(call (us )?to book|book by (phone|calling)|phone to book|appelez[- ]nous pour|prenez rendez-vous par t[ée]l[ée]phone|"
                        r"llame (al|para)|chiama per|bel ons|ligue para|answering machine|r[ée]pondeur|segreteria telefonica|contestador)", re.I)
HIRING = re.compile(r"(receptionist|front desk|admin(istrative)? assistant|office administrator|secretary|secr[ée]taire|recepcionista|receptionniste|"
                    r"segretari[ao]|receptionist|sales coordinator|customer service|virtual assistant|assistant[e]? administratif|we('| a)re hiring|join our team|"
                    r"vacature|offre d'emploi|trabaja con nosotros|lavora con noi|vagas?)", re.I)
TITLE_RE = re.compile(r"(managing partner|managing director|founder|co-founder|owner|principal( dentist)?|practice manager|clinical director|medical director|"
                      r"director|partner|dealer principal|general manager|broker|g[ée]rant|fondateur|fondatrice|propri[ée]taire|dirigeant|directeur|directrice|"
                      r"socio( director)?|fundador[a]?|propietari[oa]|titolare|fondatore|direttore|eigenaar|oprichter|directeur|s[óo]ci[oa]|diretor[a]?|propriet[áa]ri[oa])", re.I)
NAME_RE = re.compile(r"\b(?:Dr\.?|Dra\.?|Mr\.?|Mrs\.?|Ms\.?|Me|Maître|Dott\.?(?:ssa)?)?\s*([A-ZÀ-Ý][a-zà-ÿ'’-]+(?:\s+(?:de |da |van |von |del |di |le |la )?[A-ZÀ-Ý][a-zà-ÿ'’-]+){1,3})")

def _text(html):
    soup = BeautifulSoup(html, PARSER)
    for t in soup(["script", "style", "noscript"]): t.decompose()
    return soup, " ".join(soup.get_text(" ").split())

def emails_from(html, text, site_dom):
    found = set(m.group(0).strip(".").lower() for m in EMAIL_RE.finditer(text))
    for a in BeautifulSoup(html, PARSER).select('a[href^="mailto:"]'):
        found.add(urllib.parse.unquote(a["href"][7:].split("?")[0]).strip().lower())
    good = []
    for e in found:
        if SKIP_MAIL.search(e) or ROLE_JUNK.search(e) or e.endswith((".png", ".jpg", ".webp", ".svg", ".gif")) or "example." in e or "sentry" in e or "wixpress" in e:
            continue
        own = base_domain(domain(e)) == base_domain(site_dom)
        if own or FREE_MAIL.search(e):
            good.append({"email": e, "own_domain": own, "free_mail": bool(FREE_MAIL.search(e))})
    return good

def people_from(text):
    out = []
    for m in TITLE_RE.finditer(text):
        win = text[max(0, m.start() - 70): m.end() + 70]
        found = None
        for n in NAME_RE.finditer(win):
            words = n.group(1).split()
            # the regex grabs any run of capitalised words; keep the first 2-3 word span that is a real person's name
            for size in (2, 3):
                for i in range(0, len(words) - size + 1):
                    cand = " ".join(words[i:i + size])
                    if len(cand) <= 40 and not TITLE_RE.fullmatch(cand) and is_person_name(cand): found = cand; break
                if found: break
            if found: break
        if found: out.append({"name": found, "role": m.group(0).strip()})
    seen, uniq = set(), []
    for p in out:
        if p["name"].lower() not in seen: seen.add(p["name"].lower()); uniq.append(p)
    return uniq[:4]

def signs(html, text, url):
    low = html.lower(); s = []
    chat = sorted({v for k, v in CHAT.items() if k in low})
    book = sorted({v for k, v in BOOKING.items() if v and k in low})
    wa = "wa.me/" in low or "api.whatsapp.com" in low
    if not chat: s.append(("agent", f"No live chat or chatbot found ({url})"))
    if not book: s.append(("agent", f"No instant online booking found ({url})"))
    m = SLOW_REPLY.search(text)
    if m: s.append(("agent", f"Reply promise: '{m.group(0)}' ({url})"))
    m = PHONE_ONLY.search(text)
    if m: s.append(("agent", f"Phone or answering-machine booking: '{m.group(0)}' ({url})"))
    m = HIRING.search(text)
    if m: s.append(("agent", f"Hiring/admin wording: '{m.group(0)}' ({url})"))
    if wa and not chat: s.append(("agent", f"WhatsApp answered by hand, no bot ({url})"))
    yrs = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", html, re.I)]
    if yrs and max(yrs) < datetime.date.today().year - 2: s.append(("site", f"Copyright year {max(yrs)} ({url})"))
    if url.startswith("http://"): s.append(("site", f"No HTTPS ({url})"))
    gen = re.search(r'<meta name="generator" content="([^"]+)"', html, re.I)
    if gen and re.search(r"wordpress [1-4]\.|joomla [1-3]\.|drupal [5-7]", gen.group(1), re.I): s.append(("site", f"Outdated CMS: {gen.group(1)} ({url})"))
    return {"chat": chat, "booking": book, "whatsapp": wa, "signs": s}

def robots_ok(s, url):
    """Read the site's robots.txt once; if it disallows our reader (or everyone) from its home page, skip the site."""
    import urllib.robotparser
    try:
        base = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(url))
        r = s.get(base + "/robots.txt", timeout=8)
        if r.status_code >= 400 or "html" in r.headers.get("content-type", ""): return True
        rp = urllib.robotparser.RobotFileParser(); rp.parse(r.text.splitlines())
        return rp.can_fetch("BSLabsLeadResearch", base + "/")
    except Exception:
        return True

def inspect(cand, s, max_pages=6):
    """Fetch home + likely contact/team/legal pages of one company. Returns enriched candidate or None if the site is dead."""
    if not robots_ok(s, cand["website"]): return None   # the site asks crawlers to stay out: we don't read it
    home = polite_get(s, cand["website"])
    if home is None or home.status_code >= 400 or len(home.text) < 500: return None
    # Engine checks 3 (owner rules): parked/for-sale/suspended sites and sites whose newest copyright year is before last year count as not alive
    if PARKED.search(home.text[:20000].lower()): return None
    final = home.url; site_dom = domain(final)
    if site_dom != cand["domain"] and base_domain(site_dom) != base_domain(cand["domain"]):
        cand["note"] = f"redirects to {site_dom}"
    pages = [(final, home.text)]
    soup = BeautifulSoup(home.text, PARSER)
    links = []
    for a in soup.find_all("a", href=True):
        u = urllib.parse.urljoin(final, a["href"]).split("#")[0]
        if domain(u) == site_dom and any(w in u.lower() for w in PAGE_WORDS) and u not in links: links.append(u)
    for u in links[: max_pages - 1]:
        r = polite_get(s, u)
        if r is not None and r.status_code < 400: pages.append((r.url, r.text))
    emails, people, allsigns, chat, book, wa = {}, [], [], set(), set(), False
    for url, html in pages:
        _, text = _text(html)
        for e in emails_from(html, text, site_dom): emails.setdefault(e["email"], {**e, "source": url})
        for p in people_from(text): p["source"] = url; people.append(p)
        sg = signs(html, text, url); chat |= set(sg["chat"]); book |= set(sg["booking"]); wa = wa or sg["whatsapp"]
        allsigns += [x for x in sg["signs"] if not x[1].startswith("No ")]
    if not chat: allsigns.insert(0, ("agent", "No live chat or chatbot on any page read"))
    if not book: allsigns.insert(1, ("agent", "No instant online booking on any page read"))
    yrs = [int(y) for _, html in pages for y in re.findall(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(20\d{2})", html, re.I)]
    if yrs and max(yrs) < datetime.date.today().year - 1:
        cand["abandoned"] = f"last copyright year {max(yrs)}"
    cand.update({"final_url": final, "emails": list(emails.values()), "people": people, "chat": sorted(chat), "booking": sorted(book), "whatsapp": wa,
                 "signs": allsigns, "pages_read": [u for u, _ in pages]})
    return cand
