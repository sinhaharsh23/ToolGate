#!/bin/bash
# Run from a fresh extracted release. Only synthetic fixtures are modified.
set -euo pipefail
output="${1:?Provide an absolute evidence directory}"
mkdir -p "$output"
exec > >(tee "$output/release-check.txt") 2>&1

echo "Install started: $(date -u)"
start=$(date +%s)
python3 -m scripts.setup_env
docker compose up --build --wait --wait-timeout 120
docker compose ps
curl -fsS "http://127.0.0.1:${TOOLGATE_PORT:-8000}/health"
echo
echo "Install elapsed: $(($(date +%s)-start)) seconds"
docker compose run --rm --no-deps opa test /policies
docker compose exec -T gateway python -m gateway.smoke
docker compose exec -T gateway python -m gateway.demo --exercise-approval
docker compose exec -T gateway python -m gateway.console_smoke
sh scripts/verify_day4.sh

python3 - <<'PY'
import json
from pathlib import Path

additions = [
    ("files.json", "finance/reviewer.txt", "Synthetic review record"),
    ("invoices.json", "INV-003", {"invoice_id": "INV-003", "amount": 155,
        "recipient": "accounts@cehpoint.example", "note": "Synthetic review invoice"}),
]
for filename, key, value in additions:
    path = Path("fixtures") / filename
    records = json.loads(path.read_text())
    records[key] = value
    path.write_text(json.dumps(records, indent=2) + "\n")
PY
docker compose restart files invoices
docker compose up -d --wait --wait-timeout 120
docker compose exec -T gateway python - <<'PY'
import os
from gateway.identity import Identity, issue_token
from gateway.demo import call

token = issue_token(Identity("finance-agent", "finance-user"), os.environ["TOOLGATE_SIGNING_KEY"].encode())
status, result = call(token, "read_file", {"path": "finance/reviewer.txt"})
assert status == 200 and result["output"]["content"] == "Synthetic review record", (status, result)
print("PASS: reviewer-provided file read", result["request_id"])
status, result = call(token, "read_invoice", {"invoice_id": "INV-003"})
assert status == 200 and result["output"]["amount"] == 155, (status, result)
print("PASS: reviewer-provided invoice read", result["request_id"])
PY
docker compose exec -T gateway python -m gateway.export_decisions > "$output/decisions.json"
echo "RELEASE_CHECK_PASSED"
