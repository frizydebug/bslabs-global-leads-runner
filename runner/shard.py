"""One parallel part of the daily GitHub run (owner, 31 Dec: GitHub Actions, public code, ~100,000 companies a run).
Reads its share of countries x business types from free map data, reads each company's own site (24-48 at once, robots.txt respected,
a few pages per site), applies checks 1-4, 6 and 7, and writes its leads into the PRIVATE data repo under handoff/raw/<date>/.
Prints counts only: GitHub run logs of a public repo are public, so no company, name or address ever goes to stdout/stderr.
python3 -m runner.shard --shard 3 --shards 16 --data /path/to/private-repo --minutes 150 --workers 48"""
import argparse, datetime, json, os, subprocess, sys, shutil
from pathlib import Path
from zoneinfo import ZoneInfo
CODE = Path(__file__).resolve().parent.parent

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, required=True); ap.add_argument("--shards", type=int, required=True)
    ap.add_argument("--data", default=""); ap.add_argument("--minutes", type=float, default=150)
    ap.add_argument("--sealed", default="", help="write this part's results here, encrypted (public runs)")
    ap.add_argument("--workers", type=int, default=48); ap.add_argument("--pair-limit", type=int, default=2500)
    a = ap.parse_args()
    cfg = json.loads((CODE / "config/countries.json").read_text()); segs = json.loads((CODE / "config/segments.json").read_text())
    countries = sorted(k for k, v in cfg.items() if not k.startswith("_") and v.get("laneB"))
    day = datetime.datetime.now(ZoneInfo("Asia/Dubai")).date()
    # each part gets every Nth country (rotated daily so the order changes), and all business types
    rot = day.toordinal() % len(countries); countries = countries[rot:] + countries[:rot]
    mine = countries[a.shard::a.shards]
    if not mine: print(json.dumps({"shard": a.shard, "countries": 0})); return
    out = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / f"gl-shard-{a.shard}"
    shutil.rmtree(out, ignore_errors=True)
    log = open(out.parent / f"gl-shard-{a.shard}.log", "w")      # stays on the runner, never printed
    cmd = [sys.executable, "-m", "glf.run", "--lane", "B", "--countries", ",".join(mine), "--segments", ",".join(s["id"] for s in segs["segments"]),
           "--per", "0", "--workers", str(a.workers), "--minutes", str(a.minutes), "--pair-limit", str(a.pair_limit),
           "--verify-via", "mac", "--known", str(Path(a.data) / "known") if a.data else "/nonexistent", "--out", str(out), "--id-tag", f"R{os.environ.get('GITHUB_RUN_NUMBER', '0')}-{a.shard:02d}"]
    rc = subprocess.run(cmd, cwd=CODE, stdout=log, stderr=log, env={**os.environ, "PYTHONPATH": str(CODE)}).returncode
    n = sum(1 for l in open(out / "leads.jsonl") if l.strip()) if (out / "leads.jsonl").exists() else 0
    ex = len(json.loads((out / "excluded.json").read_text() or "[]")) if (out / "excluded.json").exists() else 0
    if a.sealed:
        from runner.seal import seal
        leads = [json.loads(l) for l in (out / "leads.jsonl").read_text().splitlines() if l.strip()] if n else []
        excl = json.loads((out / "excluded.json").read_text() or "[]") if ex else []
        Path(a.sealed).parent.mkdir(parents=True, exist_ok=True)
        Path(a.sealed).write_bytes(seal({"day": day.isoformat(), "shard": a.shard, "leads": leads, "excluded": excl}))
    elif a.data:
        dest = Path(a.data) / "handoff" / "raw" / day.isoformat(); dest.mkdir(parents=True, exist_ok=True)
        if n: shutil.copy(out / "leads.jsonl", dest / f"shard-{a.shard:02d}-leads.jsonl")
        if ex: shutil.copy(out / "excluded.json", dest / f"shard-{a.shard:02d}-excluded.json")
    import re
    # reasons only (no names, sites or addresses): digits and URLs are stripped so public logs carry nothing about a business
    import re, collections
    why = collections.Counter()
    if ex:
        for e in json.loads((out / "excluded.json").read_text() or "[]"):
            r = re.sub(r"https?://\S+|\(.*?\)|[\w.+-]+@[\w.-]+", "", str(e.get("reason", "")))
            why[re.sub(r"\d{4,}", "#", r)[:70].strip()] += 1
    err = ""
    if rc:
        log.flush(); tail = [l for l in open(out.parent / f"gl-shard-{a.shard}.log").read().splitlines() if l.strip()][-1:]
        m = re.match(r"^([A-Za-z_.]*(?:Error|Exception|Interrupt|Exit))", tail[0]) if tail else None
        err = m.group(1) if m else "unknown"      # error type only; the message could name a site
    print(json.dumps({"shard": a.shard, "countries": len(mine), "exit": rc, "error": err, "leads": n, "excluded": ex, "sites_read": n + ex,
                      "why_excluded": dict(why.most_common(8))}))

if __name__ == "__main__": main()
