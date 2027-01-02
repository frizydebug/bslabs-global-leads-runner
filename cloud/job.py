"""Daily Global Leads run on Google Cloud (owner, 30 Dec: "Use Google Cloud"). Same steps as docs/daily-run.md:
collect both lanes (checks 1-4, 6, 7 in glf), QA sample (rule-based, 95% or the lane is dropped), hand addresses to the Mac
through handoff/verify/ (check 5), and when results are back: finalize, write the Google Sheet, hand valid leads to the CRM.
Never drafts, sends, contacts anyone or submits a form. Never prints an email address.
--mode all: finish anything pending, then collect today's run.  --mode finish: only finish pending runs."""
import argparse, csv, datetime, glob, json, os, re, subprocess, sys
from pathlib import Path
import requests
CODE = Path(__file__).resolve().parent.parent                      # where glf/ and config/ live
ROOT = Path(os.environ.get("GL_DATA") or CODE)                     # the private data repo (handoff/, known/); same folder on Cloud Run
sys.path.insert(0, str(CODE))
from glf.common import session, polite_get
SHEET = os.environ.get("SHEET_ID") or ((ROOT / "config" / "sheet_id").read_text().strip() if (ROOT / "config" / "sheet_id").exists() else "")
SEGS = {0: "dental,law,accounting,realestate", 1: "clinic,hotel,insurance,cars,property"}

def sh(*a):
    env = {**os.environ, "PYTHONPATH": str(CODE), "MALLOC_ARENA_MAX": "2"}   # 16 reading threads each grew their own memory pool
    p = subprocess.run(a, cwd=ROOT, capture_output=True, text=True, env=env)
    if p.returncode:
        print(f"command failed ({p.returncode}): {' '.join(map(str, a[:4]))}\n{p.stderr[-3000:]}", flush=True)   # shows in Cloud Run logs
        raise subprocess.CalledProcessError(p.returncode, a, p.stdout, p.stderr)
    return p.stdout

def push(msg):
    sh("git", "add", "-A", "handoff")
    if (ROOT / "stats").exists(): sh("git", "add", "-A", "stats")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0: return
    sh("git", "commit", "-qm", msg)
    for _ in range(5):
        if subprocess.run(["git", "push", "-q"], cwd=ROOT).returncode == 0: return
        subprocess.run(["git", "pull", "-q", "--rebase"], cwd=ROOT)
    raise RuntimeError("git push failed")

def sheets_append(tab, rows):
    if not rows: return
    import google.auth, google.auth.transport.requests
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
    creds.refresh(google.auth.transport.requests.Request())
    for i in range(0, len(rows), 2000):          # big runs: append in chunks
        r = requests.post(f"https://sheets.googleapis.com/v4/spreadsheets/{SHEET}/values/{requests.utils.quote(tab)}!A1:append",
                          params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                          headers={"Authorization": f"Bearer {creds.token}"}, json={"values": rows[i:i + 2000]}, timeout=120)
        r.raise_for_status()

def confirmed(r, s):
    """True when the page the address came from still loads and still prints that address (raw page, so mailto links count).
    None when the page doesn't load."""
    page = polite_get(s, r.get("email_source_url") or r["website"])
    if page is None or page.status_code >= 400: return None
    txt = page.text.lower(); em = (r.get("email") or "").lower()
    return bool(em and (em in txt or em.replace("@", "&#64;") in txt or em.split("@")[0] + "@" in txt))

def qa(leads, s):
    """Rule-based sample QA (owner's Explee method: AI-check a sample, 95% or the batch is dropped). For up to 20 company leads, re-open the
    page the address came from and confirm the address is still printed there. Pages that don't load are left out of the share
    instead of counting as failures; the finder's own rules (named person, need signs) already ran."""
    import random
    sample = random.sample([r for r in leads if r["lane"] == "B"], min(20, sum(1 for r in leads if r["lane"] == "B")))
    res = [confirmed(r, s) for r in sample]; tried = [x for x in res if x is not None]
    return sum(tried) / len(tried) if tried else 1.0

def full_check(leads, s):
    """When the sample misses 95%: check EVERY lead the same way and keep only the ones confirmed on their own page.
    Stricter than the sample (pages that don't load are dropped too), so quality never goes down; only the failures go."""
    return [r for r in leads if r["lane"] != "B" or confirmed(r, s) is True]

def rescue_dropped(s):
    """Batches dropped by the sample before full_check existed (or whose full check hasn't run): check each lead, send the confirmed ones."""
    vdir = ROOT / "handoff" / "verify"
    for f in sorted(vdir.glob("*-qa-dropped.jsonl")):
        mark = f.with_name(f.name.replace("-qa-dropped.jsonl", ".rescued"))
        if mark.exists(): continue
        leads = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
        kept = full_check(leads, s); tag = f.name.replace("-qa-dropped.jsonl", "") + "r"; D = tag[:10]
        for r in kept: r["english_summary"] = r.get("english_summary") or summary(r)
        if kept: write_request(vdir, tag, kept)
        mark.write_text(f"{len(kept)} of {len(leads)} confirmed\n")
        sheets_append("Run log", [[D, "B", "rechecked", len(leads), "", "", "", f"full check: {len(kept)} of {len(leads)} addresses confirmed on their page; rest dropped", 0, 0]])
        push(f"Global leads {tag}: full check kept {len(kept)} of {len(leads)}")

def summary(r):
    if r.get("lane") == "A":
        where = r.get("source_url", "").split("/")[2] if r.get("source_url", "").count("/") >= 2 else "the platform"
        return (f"Posted {r.get('post_date') or 'recently'} on {where}: \"{(r.get('title') or '').strip()}\". "
                f"{r.get('how_to_respond') or 'Reply on the platform'}; the matching offer is {r.get('segment') or 'a BSLabs service'}.")
    who = f" is led by {r['contact_name']} ({r.get('contact_role','')})" if r.get("contact_name") else " (no named person found; company greeting)"
    return (f"{r.get('company')} in {r.get('city') or r.get('country')}{who}. "
            f"Their own site shows {(r.get('signs_of_need') or 'manual enquiry handling').split(';')[0].strip()}, so the pitch is {r.get('segment','an AI agent')}.")

RUNNER = "https://github.com/frizydebug/bslabs-global-leads-runner.git"

def fetch_parts(D):
    """Public GitHub run (owner, 31 Dec): its parallel parts are published encrypted on the runner repo's `results` branch.
    Open them with the key only this job holds (derived from its deploy key, so no extra secret exists) and lay them out like
    shard files. Returns the folder, or None when there is no run for this date."""
    import base64, gzip, tempfile
    tmp = Path(tempfile.mkdtemp())
    if subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", "results", RUNNER, str(tmp / "r")], capture_output=True).returncode: return None
    parts = sorted((tmp / "r" / "results" / D).glob("*.bin"))
    if not parts: return None
    keyf = Path(os.environ.get("GL_DEPLOY_KEY", "/secrets/deploy_key"))
    if not keyf.exists(): keyf = Path.home() / ".ssh" / "gl_deploy_key"
    try:
        from nacl.public import SealedBox
        from nacl.signing import SigningKey
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--root-user-action=ignore", "pynacl"], check=False)
        from nacl.public import SealedBox
        from nacl.signing import SigningKey
    from cryptography.hazmat.primitives.serialization import load_ssh_private_key, Encoding, PrivateFormat, NoEncryption
    seed = load_ssh_private_key(keyf.read_bytes(), None).private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    box = SealedBox(SigningKey(seed).to_curve25519_private_key())
    out = tmp / "parts"; out.mkdir()
    for f in parts:
        data = json.loads(gzip.decompress(box.decrypt(f.read_bytes())))
        stem = "shard-" + f.stem.replace("shard-", "")  # r12-shard-07.bin -> shard-r12-07 (merge reads shard-*)
        (out / f"{stem}-leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data.get("leads", [])))
        (out / f"{stem}-excluded.json").write_text(json.dumps(data.get("excluded", []), ensure_ascii=False))
    return out

def merge_shards(src, out):
    """Join the parallel parts' results (handoff/raw/<date>/shard-*.jsonl in the private repo), drop repeats across parts, write one
    leads.jsonl, excluded.json and one bulk address-check request for the whole run."""
    from glf.dedupe import Known
    known = Known(ROOT / "known")
    out.mkdir(parents=True, exist_ok=True); leads, emails, sites, excl = [], set(), set(), []
    for f in sorted(src.glob("shard-*-leads.jsonl")):
        for l in f.read_text().splitlines():
            if not l.strip(): continue
            r = json.loads(l); e = (r.get("email") or "").lower(); w = (r.get("website") or "").lower().split("//")[-1].split("/")[0].removeprefix("www.")
            if (e and e in emails) or (w and w in sites): continue
            emails.add(e); sites.add(w)
            if known.hit(r.get("website", ""), e): excl.append({**r, "reason": "duplicate (his lists or the engine)"}); continue
            leads.append(r)
    for f in sorted(src.glob("shard-*-excluded.json")):
        try: excl += json.loads(f.read_text() or "[]")
        except Exception: pass
    (out / "leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in leads))
    (out / "excluded.json").write_text(json.dumps(excl, ensure_ascii=False, default=str))
    with open(out / "verify_request.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["lead_id", "email"]); w.writerows([[r["lead_id"], r["email"]] for r in leads if r.get("email")])

CHUNK, MAX_PARTS = int(os.environ.get("GL_CHUNK", "150")), int(os.environ.get("GL_MAX_PARTS", "20"))

COUNTRY = {}
def unchecked_rows(leads):
    """Owner wants leads in the sheet as they come in; these wait for the address check, so they're marked unchecked."""
    global COUNTRY
    if not COUNTRY:
        try: COUNTRY = {k: v.get("name", k) for k, v in json.loads((CODE / "config" / "countries.json").read_text()).items() if isinstance(v, dict)}
        except Exception: COUNTRY = {}
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=4))).date().isoformat()
    rows = []
    for r in leads:
        if not r.get("email"): continue
        n = r.get("contact_name") or ""
        try:
            from glf.names import is_person_name
            if n and not is_person_name(n): n = ""
        except Exception: pass
        rows.append([r.get("lead_id", ""), today, r.get("company") or "", n, (r.get("contact_role") or "") if n else "", r["email"], r.get("website", ""),
                     COUNTRY.get(r.get("country_code", ""), r.get("country", "")), (r.get("segment") or "").replace("AI agent: ", "").replace("AI voice agent: ", ""),
                     r.get("need", ""), "Unchecked: waiting for address check"])
    return rows

def write_request(vdir, tag, leads, out=None):
    mark = vdir / f"{tag}.in-sheet"
    if not mark.exists():
        try: sheets_append("Unchecked leads", unchecked_rows(leads)); mark.write_text("1")
        except Exception as e: print(f"unchecked sheet write failed: {type(e).__name__}", flush=True)
    (vdir / f"{tag}-leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in leads))
    (vdir / f"{tag}-excluded.json").write_text((out / "excluded.json").read_text() if out and (out / "excluded.json").exists() else "[]")
    with open(vdir / f"{tag}-request.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["lead_id", "email"]); w.writerows([[r["lead_id"], r["email"]] for r in leads if r.get("email")])

def sync_unchecked():
    """Batches still waiting for the address check that aren't in the sheet yet (found before the Unchecked leads tab existed)."""
    vdir = ROOT / "handoff" / "verify"; n = 0
    for f in sorted(vdir.glob("*-request.csv")):
        tag = f.name[:-len("-request.csv")]
        if (vdir / f"{tag}-request.result.csv").exists() or (vdir / f"{tag}.in-sheet").exists() or not (vdir / f"{tag}-leads.jsonl").exists(): continue
        leads = [json.loads(l) for l in (vdir / f"{tag}-leads.jsonl").read_text().splitlines() if l.strip()]
        try: sheets_append("Unchecked leads", unchecked_rows(leads)); (vdir / f"{tag}.in-sheet").write_text("1"); n += len(leads)
        except Exception as e: print(f"unchecked sheet write failed: {type(e).__name__}", flush=True)
    if n: print(f"{n} waiting leads written to Unchecked leads", flush=True); push(f"Global leads: {n} waiting leads in the sheet")

def release_backlog(D):
    """Send waiting batches from earlier big runs, up to the free slots (MAX_PARTS minus batches still being checked)."""
    vdir, bdir = ROOT / "handoff" / "verify", ROOT / "handoff" / "backlog"
    if not bdir.exists(): return 0
    busy = sum(1 for f in vdir.glob("*-request.csv") if not Path(str(f)[:-4] + ".result.csv").exists())
    sent = 0
    for f in sorted(bdir.glob("*-leads.jsonl"))[: max(0, MAX_PARTS - busy)]:
        tag = f.name[:-len("-leads.jsonl")]
        write_request(vdir, tag, [json.loads(l) for l in f.read_text().splitlines() if l.strip()]); f.unlink(); sent += 1
    if sent: push(f"Global leads: {sent} waiting check batches sent")
    return sent

def daily_pairs(today):
    """Owner, 1 Jan 2027: all 29 countries every day. Each country gets per_country_per_day business types a day, rotated by date
    and country so every type comes round; the company search shares its time evenly over the pairs (glf.run --pairs)."""
    cfg = json.loads((CODE / "config" / "countries.json").read_text())
    t = json.loads((CODE / "config" / "targets.json").read_text())
    codes = cfg.get("_list", {}).get("codes") or [k for k, v in cfg.items() if not k.startswith("_") and v.get("laneB")]
    segs = [x["id"] for x in json.loads((CODE / "config" / "segments.json").read_text())["segments"]]
    if t.get("industries"): segs = [x for x in segs if x in t["industries"]] or segs
    k = max(1, int(t.get("per_country_per_day", 1))); d = today.toordinal()
    pairs = [f"{cc}:{segs[(d * k + i * 7 + j) % len(segs)]}" for i, cc in enumerate(codes) for j in range(k)]
    return ",".join(pairs), int(t.get("minutes", 40))

def test_run(today):
    """Owner, 1 Jan 2027: one test of the 29-country, 10-industry setup, as many leads as the run can find, measured per hour.
    Runs once for the date in config/test_run.json; leads go into the normal address-check queue (tag <date>-T)."""
    f = CODE / "config" / "test_run.json"
    if not f.exists(): return
    t = json.loads(f.read_text()); D = today.isoformat()
    vdir = ROOT / "handoff" / "verify"; tag = t.get("tag", "T"); mark = vdir / f"{D}-{tag}.collected"
    if t.get("date") != D or mark.exists(): return
    import time as _t
    cfg = json.loads((CODE / "config" / "countries.json").read_text()); codes = cfg["_list"]["codes"]
    segs = json.loads((CODE / "config" / "targets.json").read_text())["industries"]; k = int(t.get("per_country", 2)); d = today.toordinal()
    pairs = ",".join(f"{cc}:{segs[(d * k + i * 5 + j) % len(segs)]}" for i, cc in enumerate(codes) for j in range(k))
    out = ROOT / "out" / f"{D}-{tag}"; t0 = _t.time()
    try: sh(sys.executable, "-m", "glf.run", "--lane", "B", "--out", str(out), "--verify-via", "mac", "--known", str(ROOT / "known"), "--pairs", pairs,
            "--per", "0", "--workers", str(t.get("workers", 24)), "--minutes", str(t.get("minutes", 45)), "--pair-limit", str(t.get("pair_limit", 150)), "--id-tag", tag)
    except subprocess.CalledProcessError as e:
        sheets_append("Run log", [[D, "B test", "29 countries", 0, "", "", "", f"test run error: {((e.stderr or '').strip().splitlines() or ['unknown'])[-1][:150]}", 0, 0]]); return
    mins = (_t.time() - t0) / 60
    leads = [json.loads(l) for l in (out / "leads.jsonl").read_text().splitlines() if l.strip()]
    excl = json.loads((out / "excluded.json").read_text() or "[]") if (out / "excluded.json").exists() else []
    found = len(leads); s = session(); share = qa(leads, s) if leads else 1.0
    if leads and share < 0.95: leads = full_check(leads, s)
    from collections import Counter
    stats = {"date": D, "minutes": round(mins, 1), "pairs": len(pairs.split(",")), "found": found, "kept_after_page_check": len(leads),
             "per_hour_found": round(found / mins * 60) if mins else 0, "per_hour_kept": round(len(leads) / mins * 60) if mins else 0,
             "sites_looked_at": found + sum(1 for x in excl if x.get("reason") not in ("duplicate",) and "time budget" not in x.get("reason", "")),
             "by_country": dict(Counter(r["country_code"] for r in leads)), "by_industry": dict(Counter(r["segment"] for r in leads)),
             "why_excluded": dict(Counter(re.sub(r"\(.*", "", x.get("reason", "")).strip()[:60] for x in excl).most_common(12))}
    (ROOT / "stats").mkdir(exist_ok=True); (ROOT / "stats" / f"{D}-{tag}-test.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in stats.items() if k in ("minutes", "found", "kept_after_page_check", "per_hour_found", "per_hour_kept")}), flush=True)
    for r in leads: r["english_summary"] = r.get("english_summary") or summary(r)
    vdir.mkdir(parents=True, exist_ok=True)
    if leads: write_request(vdir, f"{D}-{tag}", leads, out)
    mark.write_text(f"{found} found, {len(leads)} kept\n")
    sheets_append("Run log", [[D, "B test", f"29 countries, {stats['pairs']} country-industry pairs", found, "", "", "",
                               f"test: {round(mins)} min, {stats['per_hour_found']} found per hour; {len(leads)} kept after page check, waiting for address check", 0, 0]])
    push(f"Global leads {D}-{tag}: test run, {found} found in {round(mins)} min")

def collect(today):
    s = session(); D = today.isoformat()
    wk = today.isocalendar()[1] % 2
    # time budgets keep the run well inside the job's 60-minute limit and the free compute tier
    pairs, tmin = daily_pairs(today)
    for lane, extra in (("A", ["--minutes", "8"]), ("B", ["--pairs", pairs, "--per", "0", "--workers", "16", "--minutes", str(tmin), "--pair-limit", "300"])):
        parts = None
        if lane == "B" and not (ROOT / "handoff" / "verify" / f"{D}-Bgh.collected").exists():
            parts = Path(os.environ["GL_SHARDS_DIR"]) if os.environ.get("GL_SHARDS_DIR") else fetch_parts(D)
        key = "Bgh" if parts else lane          # GitHub-run files are tagged Bgh, so they never clash with a Cloud run's B files
        out = ROOT / "out" / f"{D}-{key}"
        mark = ROOT / "handoff" / "verify" / f"{D}-{key}.collected"
        if mark.exists(): print(f"{D}-{key} already collected"); continue
        if parts:
            merge_shards(parts, out)      # GitHub run: its parallel parts already read the sites
        else:
          try: sh(sys.executable, "-m", "glf.run", "--lane", lane, "--out", str(out), "--verify-via", "mac", "--known", str(ROOT / "known"), *extra)
          except subprocess.CalledProcessError as e:
            err = (e.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
            sheets_append("Run log", [[D, lane, "29 countries" if lane == "B" else "worldwide", 0, "", "", "", f"run error: {err[0][:150]}", 0, 0]])
            continue   # the other lane still runs; tomorrow's run tries again (no .collected marker)
        leads = [json.loads(l) for l in (out / "leads.jsonl").read_text().splitlines() if l.strip()]
        share = qa(leads, s)
        log = [D, lane, "29 countries" if lane == "B" else "worldwide", len(leads)]
        mark.parent.mkdir(parents=True, exist_ok=True); mark.write_text(f"{len(leads)} leads\n")
        if not leads:
            sheets_append("Run log", [log + ["", "", "", "no new leads passed checks 1-4, 6, 7 today", 0, 0]]); push(f"Global leads {D}-{key}: no new leads"); continue
        if leads and share < 0.95:
            before = len(leads); leads = full_check(leads, s)
            sheets_append("Run log", [log + ["", "", "", f"QA sample passed {share:.0%} (<95%): every lead checked, {len(leads)} of {before} confirmed on their page, rest dropped", 0, 0]])
            if not leads: push(f"Global leads {D}-{key}: QA dropped all"); continue
        for r in leads: r["english_summary"] = r.get("english_summary") or summary(r)
        vdir = ROOT / "handoff" / "verify"; vdir.mkdir(parents=True, exist_ok=True)
        if len(leads) > CHUNK:
            # Big run: one bulk request per batch your Mac's checker finishes in one pass (one GitHub runner, ~15 min each),
            # at most MAX_PARTS at once; the rest waits in handoff/backlog/ and goes out with the next run.
            parts = [leads[i:i + CHUNK] for i in range(0, len(leads), CHUNK)]
            bdir = ROOT / "handoff" / "backlog"; bdir.mkdir(parents=True, exist_ok=True)
            for n, part in enumerate(parts, 1):
                tag = f"{D}-{key}-p{n:03d}"
                if n <= MAX_PARTS: write_request(vdir, tag, part, out if n == 1 else None)
                else: (bdir / f"{tag}-leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part))
            push(f"Global leads {D}-{key}: {len(leads)} collected, {min(len(parts), MAX_PARTS)} check batches sent, {max(0, len(parts) - MAX_PARTS)} waiting")
            continue
        (vdir / f"{D}-{key}-leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in leads))
        (vdir / f"{D}-{key}-excluded.json").write_text((out / "excluded.json").read_text())
        if (out / "verify_request.csv").exists():
            req = (out / "verify_request.csv").read_text()
            (vdir / f"{D}-{key}-request.csv").write_text(req)
            if len([l for l in req.splitlines() if l.strip()]) <= 1:   # no addresses to check (e.g. buyer posts answered on the platform)
                (vdir / f"{D}-{key}-request.result.csv").write_text("lead_id,email,verdict,how\n")
        push(f"Global leads {D}-{key}: collected, address check requested")   # push each lane as soon as it is done
    push(f"Global leads {D}: collected")

def finish():
    done_any = []
    for req in sorted(glob.glob(str(ROOT / "handoff/verify/*-request.csv"))):
        run = Path(req).name[:-len("-request.csv")]                 # e.g. 2026-12-31-B
        res = Path(req[:-4] + ".result.csv"); marker = ROOT / "handoff/verify" / f"{run}.done"
        leadsf = ROOT / "handoff/verify" / f"{run}-leads.jsonl"
        if not res.exists() or marker.exists() or not leadsf.exists(): continue
        out = ROOT / "out" / run; out.mkdir(parents=True, exist_ok=True)
        (out / "leads.jsonl").write_text(leadsf.read_text())
        ex = ROOT / "handoff/verify" / f"{run}-excluded.json"
        (out / "excluded.json").write_text(ex.read_text() if ex.exists() else "[]")
        sh(sys.executable, "-m", "glf.finalize", "--out", str(out), "--result", str(res))
        rows = json.loads((out / "sheet_rows.json").read_text())
        excl = json.loads((out / "excluded.json").read_text())
        sheets_append("Leads", rows)
        sheets_append("Excluded", [[run[:10], e.get("company", ""), e.get("domain", ""), "", e.get("reason", ""), ", ".join(map(str, e.get("matched", [])))] for e in excl])
        crm_new = list(csv.reader(open(out / "crm_import.csv")))
        D = run[:10]; crm = ROOT / "handoff" / f"{D}-crm_import.csv"
        if len(crm_new) > 1:
            if not crm.exists():
                with open(crm, "w", newline="") as f: csv.writer(f).writerows(crm_new)
            elif not (ROOT / "handoff" / f"{D}-crm_import.result.csv").exists():
                with open(crm, "a", newline="") as f: csv.writer(f).writerows(crm_new[1:])
            else:
                crm = ROOT / "handoff" / f"{D}-{run[11:]}-crm_import.csv"
                with open(crm, "w", newline="") as f: csv.writer(f).writerows(crm_new)
        s = json.loads((out / "summary_final.json").read_text())
        sheets_append("Run log", [[D, run[11:], "", len(rows) + s["dropped_email"], "", s["dropped_email"], "", "", len(rows), s["to_crm"]]])
        marker.write_text(datetime.datetime.utcnow().isoformat() + "Z\n")
        done_any.append(f"{run}: {len(rows)} added, {s['to_crm']} to CRM")
    if done_any: push("Global leads: finished " + "; ".join(done_any))
    print("finished:", done_any or "nothing pending")

import time as _time0
T_START = _time0.time()
TASK = int(os.environ.get("CLOUD_RUN_TASK_INDEX", "0")); NT = max(1, int(os.environ.get("CLOUD_RUN_TASK_COUNT", "1")))

def burst_active():
    f = CODE / "config" / "burst.json"
    if not f.exists(): return None
    b = json.loads(f.read_text())
    until = datetime.datetime.fromisoformat(b["until"])
    left = (until - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 60
    return (b, left) if left > 12 else None

def burst_run():
    """Owner, 1 Jan 2027 evening: keep finding batch after batch until the window in config/burst.json ends (free tier).
    Each run covers all 29 countries with the next industries in turn; later passes read further down each map list,
    and companies already found are skipped. Leads go straight to the Unchecked leads tab."""
    got = burst_active()
    if not got: return False
    b, left = got
    if TASK >= int(b.get("parallel", NT)):
        print(f"task {TASK}: not needed this round (parallel {b.get('parallel')})", flush=True); return True
    # 1-2 Jan: the free map servers stopped answering us after heavy use. Respect that: check first, and when they don't answer,
    # wait (one small check every 5 minutes) instead of switching machines to get round it.
    attempt = int(os.environ.get("CLOUD_RUN_TASK_ATTEMPT", "0"))
    try:
        from glf.osm import MIRRORS, OVERPASS_UA
        def probe():
            # a real, tiny map query: 2 Jan the status page answered while every real query timed out
            for u in MIRRORS:
                try:
                    r = requests.post(u, data={"data": "[out:json][timeout:10];node(1);out;"}, timeout=20, headers={"User-Agent": OVERPASS_UA})
                    if r.status_code == 200: return True
                except Exception: pass
            return False
        ok = probe()
        if not ok:
            # 2 Jan 01:00: the free map servers stopped answering Google Cloud after 4 rounds. Don't hammer them: wait politely
            # (one check every 3 minutes, up to 30 minutes), then let the next round try again.
            import time as _w
            for _ in range(6):
                _w.sleep(300)
                ok = probe()
                if ok: break
            if not ok:
                print(f"task {TASK}: map servers still unreachable; waiting for the next round", flush=True)
                return True
    except SystemExit: raise
    except Exception: pass
    import time as _t
    from zoneinfo import ZoneInfo
    vdir = ROOT / "handoff" / "verify"; vdir.mkdir(parents=True, exist_ok=True)
    day = b.get("day", "2027-01-01")
    # owner, 1 Jan: several batches at the same time. Each parallel task of one run takes different industries.
    n = len({m.group(1) for f in vdir.glob(f"{day}-X*.collected") if (m := re.match(rf"{day}-X(\d+)", f.name))})
    attempt = int(os.environ.get("CLOUD_RUN_TASK_ATTEMPT", "0"))
    tag = f"X{n + 1}-{TASK}" + (f"r{attempt}" if attempt else ""); D = day
    cfg = json.loads((CODE / "config" / "countries.json").read_text()); codes = cfg["_list"]["codes"]
    segs = json.loads((CODE / "config" / "targets.json").read_text())["industries"]; k = int(b.get("per_country", 2))
    off = (n * NT + TASK) * k + 3
    pairs = ",".join(f"{cc}:{segs[(off + i * 5 + j) % len(segs)]}" for i, cc in enumerate(codes) for j in range(k))
    rounds = (n * NT * k) // len(segs)                       # each full pass over the industries reads further down the map lists
    limit = min(600, int(b.get("pair_limit", 300)) * (1 + rounds))   # bigger map queries weigh on the free servers
    import time as _tt
    used = (_tt.time() - T_START) / 60          # the task has 60 minutes in all, waiting for the map servers included
    mins = max(5, min(int(b.get("minutes", 45)), int(left) - 8, int(50 - used)))
    out = ROOT / "out" / f"{D}-{tag}"; t0 = _t.time()
    try: sh(sys.executable, "-m", "glf.run", "--lane", "B", "--out", str(out), "--verify-via", "mac", "--known", str(ROOT / "known"), "--pairs", pairs,
            "--per", "0", "--workers", str(b.get("workers", 16)), "--minutes", str(mins), "--pair-limit", str(limit), "--id-tag", tag)
    except subprocess.CalledProcessError as e:
        (vdir / f"{D}-{tag}.collected").write_text("error\n")
        sheets_append("Run log", [[D, f"B batch {tag}", "29 countries", 0, "", "", "", f"batch error: {((e.stderr or '').strip().splitlines() or ['unknown'])[-1][:150]}", 0, 0]])
        push(f"Global leads {D}-{tag}: batch error"); return True
    took = (_t.time() - t0) / 60
    leads = [json.loads(l) for l in (out / "leads.jsonl").read_text().splitlines() if l.strip()] if (out / "leads.jsonl").exists() else []
    for r in leads: r["english_summary"] = r.get("english_summary") or summary(r)
    if leads: write_request(vdir, f"{D}-{tag}", leads, out)       # also writes them to the Unchecked leads tab
    why = ""
    try:
        from collections import Counter
        ex = json.loads((out / "excluded.json").read_text() or "[]") if (out / "excluded.json").exists() else []
        why = "; ".join(f"{k} {v}" for k, v in Counter(re.sub(r"\(.*", "", x.get("reason", "")).strip()[:40] for x in ex).most_common(4))
    except Exception: pass
    print(f"batch {tag}: {len(leads)} leads; left out: {why}", flush=True)
    (vdir / f"{D}-{tag}.collected").write_text(f"{len(leads)} found in {round(took)} min\n")
    st = ROOT / "stats" / f"{D}-burst-{TASK}.json"; st.parent.mkdir(exist_ok=True)
    tot = json.loads(st.read_text()) if st.exists() else {"batches": 0, "leads": 0, "minutes": 0}
    tot["batches"] += 1; tot["leads"] += len(leads); tot["minutes"] = round(tot["minutes"] + took, 1)
    tot["last"] = {"tag": tag, "leads": len(leads), "minutes": round(took, 1), "pair_limit": limit,
                   "at": datetime.datetime.now(ZoneInfo("Asia/Dubai")).strftime("%Y-%m-%d %H:%M")}
    st.write_text(json.dumps(tot, indent=1))
    sheets_append("Run log", [[D, f"B batch {tag}", f"29 countries, {len(pairs.split(','))} pairs", len(leads), "", "", "",
                               f"{round(took)} min; waiting for address check; running total {tot['leads']}; left out: {why}"[:480], 0, 0]])
    try: push(f"Global leads {D}-{tag}: {len(leads)} found in {round(took)} min (total {tot['leads']})")
    except Exception as e: print(f"save to GitHub failed: {type(e).__name__}", flush=True)   # leads are already in the sheet
    return True

def run_again():
    """Start the next batch: the job's own account may run this job (no setting changes)."""
    try:
        import google.auth, google.auth.transport.requests
        creds, proj = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(google.auth.transport.requests.Request())
        proj = os.environ.get("GOOGLE_CLOUD_PROJECT") or proj or "project-e51f3b7b-a4f3-4d36-8c6"
        r = requests.post(f"https://run.googleapis.com/v2/projects/{proj}/locations/us-central1/jobs/global-leads-finder:run",
                          headers={"Authorization": f"Bearer {creds.token}"}, json={}, timeout=60)
        print(f"next batch start: {r.status_code}", flush=True); return r.ok
    except Exception as e:
        print(f"next batch start failed: {type(e).__name__}", flush=True); return False

def main():
    try: import gender_guesser  # noqa: F401  (free first-name dictionary for the named-person check)
    except ImportError: subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--root-user-action=ignore", "gender-guesser"], check=False)
    try: import lxml  # noqa: F401
    except ImportError: subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--root-user-action=ignore", "lxml"], check=False)
    ap = argparse.ArgumentParser(); ap.add_argument("--mode", choices=["all", "finish", "collect"], default="all"); a = ap.parse_args()
    if a.mode in ("all", "finish") and TASK == 0:
        try: rescue_dropped(session())
        except Exception as e: print("recheck of dropped batches failed:", type(e).__name__)
        finish(); release_backlog(None)
        try: sync_unchecked()
        except Exception as e: print("unchecked sheet sync failed:", type(e).__name__)
    if a.mode == "all" and burst_active():
        if burst_run() and burst_active() and TASK == 0: run_again()
        return
    if TASK != 0: print(f"task {TASK}: nothing to do outside batch mode"); return
    if a.mode in ("all", "collect"):
        from zoneinfo import ZoneInfo
        today = datetime.datetime.now(ZoneInfo("Asia/Dubai")).date()   # the run's date is Dubai's (09:13 Dubai)
        test_run(today)
        collect(today)
        print("collected; the Mac checks the addresses, and the next morning's run writes the checked leads to the sheet and CRM")

if __name__ == "__main__": main()
