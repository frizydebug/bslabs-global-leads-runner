"""Second half of a daily run when addresses are checked on the owner's Mac (owner, 30 Dec: "Use my Mac").
Step 1 (glf.run with --verify-via mac) writes <out>/verify_request.csv (lead_id,email) and the daily task commits it to
handoff/verify/<run-id>-request.csv. The outreach engine on the Mac picks it up, runs the GitHub mailbox check and every free
checker in bulk, and commits handoff/verify/<run-id>-request.result.csv (lead_id,email,verdict,how) with verdict valid|invalid|unsure.
Step 2 (this module) keeps only valid addresses, writes the final sheet_rows.json and crm_import.csv, and lists the rest in excluded.json.
  python3 -I -m glf.finalize --out out/2026-12-31 --result handoff/verify/2026-12-31-B-request.result.csv"""
import argparse, csv, json, datetime
from pathlib import Path
from .rows import sheet_row, write_csv, CRM_COLS

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--result", required=True)
    a = ap.parse_args(); out = Path(a.out)
    leads = [json.loads(l) for l in (out / "leads.jsonl").read_text().splitlines() if l.strip()]
    res = {r["lead_id"]: r for r in csv.DictReader(open(a.result))}
    excl = json.loads((out / "excluded.json").read_text() or "[]")
    kept = []
    for r in leads:
        if not r.get("email"): kept.append(r); continue
        v = res.get(r["lead_id"])
        if v and v["verdict"] == "valid" and v["email"].lower() == r["email"].lower():
            r["email_check"] = f"Valid ({v['how']})"
            r["crm_status"] = "Waiting for engine import" if (r["lane"] == "B" or int(r.get("fit") or 0) >= 4) else "Not sent to CRM"
            kept.append(r)
        else:
            excl.append({**r, "reason": f"email {v['verdict'] if v else 'not checked'} ({v['how'] if v else 'no result'})"})
    (out / "final_leads.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
    (out / "excluded.json").write_text(json.dumps(excl, ensure_ascii=False, default=str))
    (out / "sheet_rows.json").write_text(json.dumps([sheet_row(r) for r in kept], ensure_ascii=False))
    write_csv(out / "crm_import.csv", CRM_COLS, [[r.get("lead_id"), r.get("company"), r.get("contact_name"), r.get("contact_role"), r.get("email"),
              r.get("email_kind"), r.get("country"), r.get("country_code"), r.get("language"), r.get("tz", ""), r.get("segment"), r.get("website"),
              r.get("need"), r.get("signs_of_need"), r.get("service_page_url"), f"global-leads {datetime.date.today()}", r.get("source_url"), r.get("email_check", "")]
              for r in kept if r.get("crm_status", "").startswith("Waiting")])
    s = {"kept": len(kept), "dropped_email": len(leads) - len(kept), "to_crm": sum(1 for r in kept if r.get("crm_status", "").startswith("Waiting"))}
    (out / "summary_final.json").write_text(json.dumps(s)); print(json.dumps(s))

if __name__ == "__main__": main()
