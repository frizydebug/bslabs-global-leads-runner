"""Daily run. Example:
  python -I -m glf.run --lane B --countries GB,FR,ES --segments dental,law --per 15 --out out/2026-12-31
  python -I -m glf.run --lane A --out out/2026-12-31
Writes: leads.jsonl, sheet_rows.json (append to the sheet), crm_import.csv (outreach engine), excluded.json, qa_sample.jsonl, summary.json.
Collects only: never drafts or sends anything."""
import argparse, gc, json, random, datetime, os, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .common import load, session, domain, base_domain
from . import osm, site, lane_a, registries
from .dedupe import Known
from .verify import precheck
from .names import is_person_name
import re
PUBLIC = re.compile(r"centro de sa[uú]de|centre d.aten|atenci[oó] prim[aà]ria|aten[cç][aã]o prim[aá]ria|casa della comunit|centro vaccinale|\basl\b|\bausl\b|servicio (andaluz|madrile)|\bimss\b|\bissste\b|ministerio|ayuntamiento|comune di|c[aâ]mara municipal", re.I)
from .rows import sheet_row, write_csv, CRM_COLS
from . import mailcheck

def pick_contact(c, seg):
    own = [e for e in c["emails"] if e["own_domain"]]
    people = c["people"]
    personal = None
    for p in people:
        first = p["name"].split()[0].lower(); last = p["name"].split()[-1].lower()
        for e in own:
            local = e["email"].split("@")[0]
            if first in local or last in local: personal = (p, e); break
        if personal: break
    if personal: return personal[0], personal[1], "personal"
    inbox = next((e for e in own if e["email"].split("@")[0] in ("info", "contact", "hello", "office", "reception", "recepcao", "geral", "admin", "enquiries", "bonjour", "kontakt", "secretaria", "segreteria")), own[0] if own else (c["emails"][0] if c["emails"] else None))
    roles = [r.lower() for r in seg["roles"]]
    person = next((p for p in people if any(r in p["role"].lower() for r in roles)), people[0] if people else None)
    return person, inbox, "company_inbox"

def mem_high(frac=0.8):
    """1 Jan tests T2/T3/T5: the container ran out of memory and the finder was killed, losing the run. Stop taking new
    sites once the container is near its limit, so what was found still gets saved."""
    try:
        for cur, mx in (("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.max"),
                        ("/sys/fs/cgroup/memory/memory.usage_in_bytes", "/sys/fs/cgroup/memory/memory.limit_in_bytes")):
            if os.path.exists(cur):
                m = open(mx).read().strip()
                if m != "max" and int(m) < 1 << 50: return int(open(cur).read()) > frac * int(m)
    except Exception: pass
    try:
        for l in open("/proc/self/status"):
            if l.startswith("VmRSS:"): return int(l.split()[1]) * 1024 > 650 * 2**20
    except Exception: pass
    return False

def lane_b(args, cfg, segs, known, s, outdir):
    leads, excluded = [], []
    comp = set(segs["competitors"])
    byid = {x["id"]: x for x in segs["segments"]}
    if args.pairs:   # owner, 1 Jan: every country every day -> explicit (country, business type) pairs, time shared evenly
        pairs = [(p.split(":")[0], byid[p.split(":")[1]]) for p in args.pairs.split(",") if p.split(":")[1] in byid]
    else:
        pairs = [(cc, seg) for cc in args.countries for seg in segs["segments"] if seg["id"] in args.segments]
    start = time.time()
    for n, (cc, seg) in enumerate(pairs):
        if not cfg[cc]["laneB"]: excluded.append({"country": cc, "reason": "not on the owner's 29-country list"}); continue
        if time.time() > args.deadline: excluded.append({"country": cc, "segment": seg["id"], "reason": "time budget reached, not searched today"}); continue
        gc.collect()
        if mem_high(): excluded.append({"country": cc, "segment": seg["id"], "reason": "memory limit reached, not searched today"}); continue
        # each pair gets an equal share of what's left, so the first countries can't use up the whole day
        if True:
            share = (args.deadline - time.time()) / (len(pairs) - n) if args.deadline != float("inf") else None
            try: cands = osm.fetch(cc, seg["osm"], limit=args.per * 8 if args.per else args.pair_limit, s=s, budget=max(30, share * 0.5) if share else None)
            except Exception as e: excluded.append({"country": cc, "segment": seg["id"], "reason": f"OpenStreetMap error: {type(e).__name__} {str(e)[:25]}"}); continue
            # the reading share starts once the map lookup is back (1 Jan test: slow lookups ate whole shares and nothing was read)
            slot_end = min(args.deadline, time.time() + (args.deadline - time.time()) / (len(pairs) - n)) if args.deadline != float("inf") else float("inf")
            random.shuffle(cands); got = 0
            fresh = []
            for c in cands:
                if c["domain"] in comp or base_domain(c["domain"]) in comp: continue
                if known.hit(c["website"]): excluded.append({**c, "reason": "duplicate", "matched": known.hit(c["website"])}); continue
                fresh.append(c)
            # read the company sites in parallel (bulk), stopping at the time budget
            def _read(c):
                if time.time() > slot_end or mem_high(): return (c, "late")
                ss = session()
                try: return (c, site.inspect(c, ss))
                except Exception: return (c, None)
                finally: ss.close()
            with ThreadPoolExecutor(max(1, args.workers)) as ex: read = list(ex.map(_read, fresh if not args.per else fresh[: args.per * 4]))
            for c0, c in read:
              try:   # 1 Jan: one odd address (no @) crashed a whole batch; a bad site now costs only itself
                  if args.per and got >= args.per: break
                  if c == "late": continue
                  if not c: excluded.append({"company": "", "website": "", "reason": "site down, parked or closed to crawlers"}); continue
                  if c.get("abandoned"): excluded.append({**c, "reason": f"site looks abandoned ({c['abandoned']}), engine rule"}); continue
                  person, mail, kind = pick_contact(c, seg)
                  if not person and cc in registries.LOOKUP:
                      regs = registries.LOOKUP[cc](c, s)
                      if regs: person = {"name": regs[0]["name"], "role": regs[0]["role"], "source": regs[0]["source"]}
                  agent = [x[1] for x in c["signs"] if x[0] == "agent"]; web = [x[1] for x in c["signs"] if x[0] == "site"]
                  strong = [x for x in agent if not x.startswith("No ")]
                  if not mail or "@" not in (mail.get("email") or ""): excluded.append({**c, "reason": "no printed email"}); continue
                  if mail["email"].split("@")[1].startswith("pec.") or PUBLIC.search(c.get("company") or ""):
                      excluded.append({**c, "reason": "public body or certified-mail (PEC) address, not a buyer"}); continue
                  if person and not is_person_name(person["name"]): person = None
                  person = person or {"name": "", "role": "", "source": ""}   # owner, 30 Dec: named person first, company greeting if none
                  if known.hit(c["website"], mail["email"]): excluded.append({**c, "reason": "duplicate"}); continue
                  status, why = precheck(mail["email"])
                  if status == "bad": excluded.append({**c, "reason": f"email: {why}"}); continue
                  if status == "hold" and kind != "personal": excluded.append({**c, "reason": f"email: {why}"}); continue
                  if len(agent) < 2 and not strong: excluded.append({**c, "reason": "no clear agent sign"}); continue
                  fit = min(5, 2 + len(strong) + (1 if not c["chat"] and not c["booking"] else 0))
                  r = {"lane": "B", "source_url": c["source_url"], "company": c["company"], "contact_name": person["name"], "contact_role": person["role"],
                       "email": mail["email"], "email_kind": kind, "email_source_url": mail.get("source", ""), "website": c["final_url"], "country": cfg[cc]["name"],
                       "city": c.get("city", ""), "country_code": cc, "language": cfg[cc]["lang"], "tz": cfg[cc]["tz"], "segment": seg["name"],
                       "need": seg.get("need") or f"{seg['name'].split(': ')[-1].capitalize()} that answers and books enquiries instantly, at any hour.",
                       "signs_of_need": "; ".join(agent + web), "service_page_url": seg["page"], "fit": fit,
                       "fit_reason": f"{len(strong)} clear agent sign(s); chat: {', '.join(c['chat']) or 'none'}; booking: {', '.join(c['booking']) or 'none'}",
                       "email_check": "Pending: bulk check in your outreach engine" + (" (free-mail)" if mail.get("free_mail") else ""),
                       "dup": "New: not in your lead sheets (engine check at import)", "pages_read": c["pages_read"], "needs_summary": True}
                  leads.append(r); known.add(c["website"], mail["email"]); got += 1
              except Exception as e:
                excluded.append({"company": (c or {}).get("company", "") if isinstance(c, dict) else "", "reason": f"skipped: {type(e).__name__}"})
    return leads, excluded

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", choices=["A", "B"], required=True); ap.add_argument("--countries", default="GB,IE,FR,ES,NL,IT,PT,AE,US,AU,CA")
    ap.add_argument("--pairs", default="", help="country:business-type pairs, e.g. US:dental,CA:law (overrides --countries/--segments)")
    ap.add_argument("--segments", default="dental,law,accounting,realestate"); ap.add_argument("--per", type=int, default=5)
    ap.add_argument("--known", default=os.environ.get("GLF_KNOWN", "/mnt/project-files/global-leads/known")); ap.add_argument("--out", required=True)
    ap.add_argument("--start-id", type=int, default=1); ap.add_argument("--no-mailcheck", action="store_true")
    ap.add_argument("--verify-via", choices=["mac", "cloud"], default="mac")
    ap.add_argument("--workers", type=int, default=1, help="company sites read at once")
    ap.add_argument("--pair-limit", type=int, default=400, help="most map entries per country and business type")
    ap.add_argument("--id-tag", default="", help="added to lead ids so parallel parts never clash, e.g. 07")
    ap.add_argument("--minutes", type=float, default=0, help="time budget for collecting (0 = none); the run stops searching after it")
    a = ap.parse_args(); a.countries = a.countries.split(","); a.segments = a.segments.split(",")
    a.deadline = time.time() + a.minutes * 60 if a.minutes else float("inf")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cfg, segs, s, known = load("countries.json"), load("segments.json"), session(), Known(a.known)
    if a.lane == "B": leads, excl = lane_b(a, cfg, segs, known, s, out)
    else:
        leads, excl = [], []
        allowed = set(cfg.get("_list", {}).get("codes", []))
        for r in lane_a.collect(14, s):
            cc = (r.get("country_code") or "").upper()
            if allowed and cc and cc not in allowed: excl.append({**r, "reason": "outside the owner's 29-country list"}); continue
            if r.get("email") and known.hit("", r["email"]): excl.append({**r, "reason": "duplicate"}); continue
            r.update({"email_check": "Pending: bulk check in your outreach engine" if r.get("email") else "No email (reply on the platform)", "needs_summary": True,
                      "dup": "New", "company": r.get("company", ""), "fit": 3}); leads.append(r)
    # Check 5 (owner, 30 Dec): every address, in bulk: GitHub mailbox check, then every free checker; only clear deliverable stays
    if a.verify_via == "mac":
        # Owner, 30 Dec: "Use my Mac" -> addresses are checked by the outreach engine on the Mac (glf/finalize.py finishes the run)
        write_csv(out / "verify_request.csv", ["lead_id", "email"], [])  # filled after ids are set, below
    elif os.environ.get("CHECK_KEY") and not a.no_mailcheck:
        verdicts = mailcheck.check_all([r["email"] for r in leads if r.get("email")])
        kept = []
        for r in leads:
            if not r.get("email"): kept.append(r); continue
            v, how = verdicts.get(r["email"], ("unsure", "not checked"))
            if v == "valid": r["email_check"] = f"Valid ({how})"; kept.append(r)
            else: excl.append({**r, "reason": f"email {v} ({how})"})
        leads = kept
    else:
        for r in leads:
            if r.get("email"): r["email_check"] = "Not checked yet (CHECK_KEY missing): must not leave the sheet"
    from zoneinfo import ZoneInfo
    today = datetime.datetime.now(ZoneInfo("Asia/Dubai")).strftime("%Y%m%d")   # run date in Dubai, like the schedule
    for i, r in enumerate(leads, a.start_id):
        r["lead_id"] = f"GL-{today}-{a.lane}{a.id_tag + '-' if a.id_tag else ''}{i:03d}"
        r["crm_status"] = "Waiting for engine import" if r.get("email_check", "").startswith("Valid") and (r["lane"] == "B" or int(r.get("fit") or 0) >= 4) else "Not sent to CRM"
    if a.verify_via == "mac":
        for r in leads:
            if r.get("email"): r["email_check"] = "Waiting for the Mac address check"
        write_csv(out / "verify_request.csv", ["lead_id", "email"], [[r["lead_id"], r["email"]] for r in leads if r.get("email")])
    (out / "leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in leads))
    (out / "excluded.json").write_text(json.dumps(excl, ensure_ascii=False, default=str))
    (out / "qa_sample.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in random.sample(leads, min(len(leads), 20))))
    (out / "sheet_rows.json").write_text(json.dumps([sheet_row(r) for r in leads], ensure_ascii=False))
    write_csv(out / "crm_import.csv", CRM_COLS, [[r.get("lead_id"), r.get("company"), r.get("contact_name"), r.get("contact_role"), r.get("email"), r.get("email_kind"),
              r.get("country"), r.get("country_code"), r.get("language"), r.get("tz", ""), r.get("segment"), r.get("website"), r.get("need"), r.get("signs_of_need"),
              r.get("service_page_url"), f"global-leads {datetime.date.today()}", r.get("source_url"), r.get("email_check", "")] for r in leads if r["crm_status"].startswith("Waiting")])
    summ = {"lane": a.lane, "found": len(leads), "excluded": len(excl), "by_country": {}}
    for r in leads: summ["by_country"][r.get("country_code") or "?"] = summ["by_country"].get(r.get("country_code") or "?", 0) + 1
    (out / "summary.json").write_text(json.dumps(summ)); print(json.dumps(summ))

if __name__ == "__main__": main()
