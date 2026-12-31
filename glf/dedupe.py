"""Drops leads already in the owner's lists. Known domains/emails come from files exported from his lead sheets
(known_domains.txt / known_emails.txt) plus, when present, an export from the outreach engine on his Mac (engine_domains.txt)."""
import hashlib
from pathlib import Path
from .common import domain, base_domain

class Known:
    def __init__(self, folder):
        f = Path(folder); self.d, self.e = set(), set()
        for n in ("known_domains.txt", "engine_domains.txt"):
            if (f / n).exists(): self.d |= {l.strip().lower() for l in (f / n).read_text().splitlines() if l.strip()}
        for n in ("known_emails.txt", "engine_emails.txt"):
            if (f / n).exists(): self.e |= {l.strip().lower() for l in (f / n).read_text().splitlines() if l.strip()}
        # engine_hashes.txt: SHA-256 of lowercased domains and emails from the outreach engine and UAE/US lists (no addresses stored)
        self.h = set()
        kd = Path(__file__).resolve().parent.parent / "known"  # split in parts: GitHub's 100 MB file limit
        for p in [f / "engine_hashes.txt", *sorted(kd.glob("*hashes*.txt"))]:
            if p.exists(): self.h |= {l.strip() for l in p.read_text().splitlines() if l.strip()}
    def hit(self, website="", email=""):
        d = domain(website) or domain(email); hits = [x for x in {d, base_domain(d)} if x and x in self.d]
        if email and email.lower() in self.e: hits.append(email.lower())
        for v in {d, base_domain(d), (email or "").lower()} - {""}:
            if hashlib.sha256(v.encode()).hexdigest() in self.h: hits.append("engine:" + v)
        return hits
    def add(self, website="", email=""):
        d = domain(website) or domain(email)
        if d: self.d.add(d)
        if email: self.e.add(email.lower())
