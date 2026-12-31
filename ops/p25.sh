#!/bin/bash
# Runs ops/p25.py once as a Cloud Run job in the owner's project, prints the result, then deletes the test job.
R=us-central1
gcloud run jobs delete port25-test --region $R --quiet >/dev/null 2>&1
gcloud run jobs create port25-test --region $R --image docker.io/library/python:3.12-slim --max-retries 0 --task-timeout 120 \
  --command bash --args=-c,"python3 -c \"\$(curl -s https://raw.githubusercontent.com/frizydebug/bslabs-global-leads-runner/main/ops/p25.py || python3 -c 'import urllib.request as u;print(u.urlopen(\"https://raw.githubusercontent.com/frizydebug/bslabs-global-leads-runner/main/ops/p25.py\").read().decode())')\"" \
  --execute-now --wait >/dev/null 2>&1; echo "job exit: $?"
sleep 15
gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="port25-test"' --limit 10 --format='value(textPayload)' --freshness=15m | grep -E "OPEN|BLOCKED|rror"
gcloud run jobs delete port25-test --region $R --quiet >/dev/null 2>&1; echo P25-DONE
