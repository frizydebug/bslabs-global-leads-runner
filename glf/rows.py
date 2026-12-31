"""Shapes leads into the BSLabs Global Leads sheet columns (Lead Scout columns plus lane/contact/email/language/segment/signs)
and into the outreach engine's import CSV."""
import csv, datetime
SHEET_COLS = ["Lead ID", "Date found", "Lane", "Source URL", "Who is asking", "Contact name", "Contact role", "Email", "Email check", "Their website",
              "Country/City", "Country code", "Language", "Segment", "What they need", "Signs of need", "Matching BSLabs service", "Service page URL", "Budget",
              "Deadline", "Reference/tender code", "How to respond", "Fit (1-5)", "Fit reason", "English summary", "Duplicate check", "CRM status", "Status",
              "Prototype link", "Proposal PDF (Drive)", "Suggested price (owner to confirm)", "Builder notes", "Submitted on"]
CRM_COLS = ["lead_id", "business", "person_name", "person_title", "email", "email_kind", "country", "country_code", "language", "tz", "niche", "website",
            "need", "signs_of_need", "service_page_url", "source", "source_url", "email_check"]

def sheet_row(r):
    return [r["lead_id"], str(datetime.date.today()), "A: buyer asking now" if r["lane"] == "A" else "B: good-fit company", r.get("source_url", ""),
            r.get("company", ""), r.get("contact_name", ""), r.get("contact_role", ""), r.get("email", ""), r.get("email_check", ""), r.get("website", ""),
            ", ".join(x for x in [r.get("country", ""), r.get("city", "")] if x), r.get("country_code", ""), r.get("language", ""), r.get("segment", ""),
            r.get("need") or r.get("title", ""), r.get("signs_of_need", ""), r.get("segment", ""), r.get("service_page_url", ""), r.get("budget", ""), r.get("deadline", ""), "",
            r.get("how_to_respond", ""), r.get("fit", ""), r.get("fit_reason", ""), r.get("english_summary", ""), r.get("dup", ""), r.get("crm_status", ""), "New",
            "", "", "", r.get("notes", ""), ""]

def write_csv(path, cols, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(cols); w.writerows(rows)
