# BSLabs global lead finder (runner)

Code for the daily lead finder that runs on GitHub Actions (`.github/workflows/daily.yml`). It reads public business listings from
OpenStreetMap, then each company's own public website (robots.txt respected, a few pages per site), and keeps businesses that print
a contact address and show a need for an AI agent or a better website.

This repository holds code only. Results, lead lists and settings live in a private repository; the workflow reaches it with a
short-lived Google Cloud credential (keyless OIDC), so no secret is stored here, and run logs print counts only.
