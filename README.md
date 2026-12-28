# ToolGate

ToolGate is a local least-privilege gateway for agent tool calls. It checks
signed agent credentials, task assignments and arguments against Open Policy
Agent (OPA), holds risky calls for administrator review and keeps a SQLite
decision log. The browser console supports policy comparisons, versioning,
rollback and dry-run.

## Development status

Days 1–4 implementation is in place. The final release and clean-machine
acceptance test are planned for Day 5.

## Start with Docker

Install Docker with Compose and Python 3.12 or newer on the host. From the
project directory, run:

```sh
python3 -m scripts.setup_env
docker compose up --build --wait --wait-timeout 120
```

The setup script creates two independent random credentials in a private
`.env` file. It preserves valid existing credentials and refuses to replace
an incomplete configuration. Open http://127.0.0.1:8000/console and enter
the value of `TOOLGATE_ADMIN_TOKEN` from your local file. Never share either
credential. The API documentation is available at /docs.

Only the gateway is published to the host loopback interface. OPA and mock
tools use the Compose network. This configuration is intended for local
evaluation, not a public deployment.

## Local tests

Install the development dependencies with `python3 -m pip install -e '.[dev]'`,
then run `python3 -m unittest discover -s tests -v`.
Run `opa test policies -v` with OPA 1.x installed to test the Rego policy.
The Rego tests must be run before publishing changes.

## Example request

Issue a development token with the same signing key used by the gateway.
The sample task `finance-summary` permits the finance agent to read files
under `finance/`. Send a POST to `/tools/call` with a Bearer token and
`{"task_id":"finance-summary","tool":"read_file","arguments":{"path":"finance/summary.txt"}}`.

## Stop

Run `docker compose down`. To also remove local decision records, run
`docker compose down --volumes` after exporting any logs you need.

## Local demo after starting Compose

In a second terminal, from the project root, load the same key:

```sh
set -a
. ./.env
set +a
TOKEN=$(python3 -m scripts.issue_token)
curl -s http://127.0.0.1:8000/tools/call \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"task_id":"finance-summary","tool":"read_file","arguments":{"path":"finance/summary.txt"}}'
```

Change the path to `legal/contract.txt` to check the denial response.
These commands require a POSIX shell such as the macOS default zsh.
Do not share the signing key or token. The development token issuer runs
locally and is not an HTTP endpoint.

## Day 1 verification

Install development dependencies with `python -m pip install -e '.[dev]'`,
then run `python -m unittest discover -s tests -v`. API tests use a policy
stub; they do not replace the Compose integration check.

With the signing key set in `.env`, run:

```sh
docker compose run --rm --no-deps opa test /policies -v
docker compose up --build -d
docker compose exec -T gateway python -m gateway.smoke
```

The smoke check sends an allowed and a denied request through the running
gateway, OPA and file service. If the services are still starting, retry the
smoke check once they are ready. See [architecture](docs/architecture.md) for
the current security boundaries and development limitations.

## Day 2: tools and approvals

The Compose stack includes synthetic file, email and invoice services. No real
email is sent and no real invoice is issued. Use the first-run setup command
above to generate the local signing key and separate administrator token.

Start the stack with `docker compose up --build -d`. Run the scripted scenario
inside the gateway container after the services are ready.

```sh
docker compose exec -T gateway python -m gateway.demo
```

The scenario reads a normal invoice, follows an untrusted note in a second
invoice, verifies that the external email is blocked and submits an internal
invoice email for approval. The output includes the request ID.

An administrator can inspect pending requests with
`GET /admin/approvals` using the administrator bearer token. Submit
`POST /admin/approvals/{request_id}` with
`{"approved":true,"reason":"Reviewed the recipient and content."}`.
The agent polls `GET /requests/{request_id}` with its own credential and, once
approved, calls `POST /requests/{request_id}/execute`. Requests expire after
five minutes. The gateway checks the current policy again before executing.
A second execution attempt is rejected.

For automated testing only, the following command simulates the administrator
review inside the local container.

```sh
docker compose exec -T gateway python -m gateway.demo --exercise-approval
```

## JSON-RPC

Send a JSON-RPC 2.0 `tools/call` request to `POST /rpc` with the agent bearer
credential and the `X-Task-Id` header. The parameters contain `name` and
`arguments`. The HTTP and JSON-RPC routes share the same authorization path.

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"read_invoice","arguments":{"invoice_id":"INV-001"}}}
```

## Policy tests

```sh
docker compose run --rm --no-deps opa test /policies -v
```

Rate counters use fixed UTC minute windows per agent and tool. All attempts
count, including denied calls and approval rechecks. The policy limits are in
`policies/data.json`. Invoice issuance is restricted to 08:00–18:00 UTC.

## Day 3: administrator console

Start the Compose stack and open http://127.0.0.1:8000/console. Sign in with
the separate `TOOLGATE_ADMIN_TOKEN` from your local `.env`.
The console includes a live decision stream, searchable logs, approval review,
rule hit counts, policy history and enforcement settings.

The policy editor tests a draft against up to 200 recent recorded calls using
the OPA CLI. Publishing requires a successful test of the exact source against
the current version. Rollback activates a previous source as a new version.
Recorded email bodies and common secret fields are redacted, so policies that
depend on those values cannot be fully compared using the recorded calls.
The active policy and history persist in the gateway's SQLite volume.

Dry-run executes registered tools even when policy would deny or require
approval. It retains identity and service-availability checks and records the
original policy outcome. Use it only with safe tools. Switch back to enforcement
in the console when the test is finished.

Run the automated console integration check on a fresh test stack with

```sh
docker compose exec -T gateway python -m gateway.console_smoke
```

This check publishes and rolls back a test policy and temporarily enables
dry-run. Avoid running it against an installation in active use.

## Day 4: hardening and integration verification

All five services have health checks. The gateway waits for healthy services
at startup. `GET /health` returns HTTP 200 while OPA is reachable and HTTP 503
with `{"status":"degraded","opa":"down"}` when OPA is unavailable. The console
remains available to show the outage. Valid tool calls fail closed in both
enforcement modes during an outage.

The gateway rejects malformed requests before policy evaluation, including
unknown fields on registered tools, incorrect value types, non-finite or
non-positive invoice amounts, multiple email recipients, and request bodies
over 128 KiB. Valid calls denied by policy are recorded with the matched
rule. Invalid credentials and malformed requests receive an HTTP error
before the decision stage. Agent tokens expire within one hour, and the
administrator credential cannot equal the signing key.

Run the live integration checks on a synthetic test stack with the original
policy active and enforcement enabled:

```sh
docker compose up --build --wait --wait-timeout 120
docker compose run --rm --no-deps opa test /policies -v
docker compose exec -T gateway python -m gateway.smoke
docker compose exec -T gateway python -m gateway.demo --exercise-approval
docker compose exec -T gateway python -m gateway.console_smoke
sh scripts/verify_day4.sh
```

The last script checks blocked and held actions in the audit log, malformed
arguments and tampered credentials. It stops OPA deliberately, checks all
registered tools in both modes, restarts OPA, verifies recovery and checks
the email rate limit. It leaves enforcement enabled and adds synthetic
decision records and an approval request. Do not run it on an installation
connected to real tools. The GitHub Actions workflow runs these checks
against a fresh stack.

If Docker is unavailable, start Docker Desktop before retrying. If the
gateway is unhealthy, use `docker compose ps` and
`docker compose logs --tail=50 gateway opa` to investigate.
Do not include credentials in troubleshooting logs or screenshots.
