#!/bin/sh
# Run only against a local synthetic test stack. Deliberately stops OPA.
set -eu
docker compose exec -T gateway python -m gateway.day4_smoke online
docker compose stop opa
trap 'docker compose start opa' EXIT
docker compose exec -T gateway python -m gateway.day4_smoke offline
docker compose start opa
trap - EXIT
attempt=0
until docker compose exec -T gateway python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=3)' >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then
        echo "OPA did not recover within the expected time." >&2
        exit 1
    fi
    sleep 2
done
docker compose exec -T gateway python -m gateway.day4_smoke recovered
