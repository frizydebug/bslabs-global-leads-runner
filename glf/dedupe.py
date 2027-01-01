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
        # 2.5M hashes as Python strings took ~700 MB and ran the 1 GiB Cloud job out of memory (1 Jan). Keep only the first
        # 64 bits of each, as one sorted array of ints (~20 MB), read line by line. A false match is ~1 in 10^12 per lookup.
        from array import array
        kd = Path(__file__).resolve().parent.parent / "known"  # split in parts: GitHub's 100 MB file limit
        seen, vals = set(), []
        for p in [f / "engine_hashes.txt", *sorted(kd.glob("*hashes*.txt"))]:
            if not p.exists() or p.resolve() in seen: continue
            seen.add(p.resolve())
            with open(p) as fh:
                for l in fh:
                    l = l.strip()
                    if len(l) >= 16: vals.append(int(l[:16], 16))
        vals.sort(); self.h = array("Q", vals); del vals
        # leads this finder already found (every batch waiting for or past the address check), so back-to-back runs
        # never hand the same company twice (1 Jan: owner asked for batch after batch)
        import json
        for q in [*sorted((kd.parent / "handoff").glob("*/*-leads.jsonl"))]:
            try:
                for l in open(q):
                    if l.strip():
                        r = json.loads(l); self.add(r.get("website", ""), r.get("email", ""))
            except Exception: pass
    def _inh(self, hexd):
        import bisect
        x = int(hexd[:16], 16); i = bisect.bisect_left(self.h, x)
        return i < len(self.h) and self.h[i] == x
    def hit(self, website="", email=""):
        d = domain(website) or domain(email); hits = [x for x in {d, base_domain(d)} if x and x in self.d]
        if email and email.lower() in self.e: hits.append(email.lower())
        for v in {d, base_domain(d), (email or "").lower()} - {""}:
            if self._inh(hashlib.sha256(v.encode()).hexdigest()): hits.append("engine:" + v)
        return hits
    def add(self, website="", email=""):
        d = domain(website) or domain(email)
        if d: self.d.add(d)
        if email: self.e.add(email.lower())
