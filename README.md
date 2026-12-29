# ToolGate 1.0.0

ToolGate is a local least-privilege gateway for AI agent tool calls. It verifies
signed agent credentials and task assignments, asks Open Policy Agent (OPA)
for a decision, holds risky actions for administrator review and records each
authorization decision in SQLite. The browser console supports search, live
events, policy comparison, version history, rollback and dry-run.

## Quick start

**Requirements:** Docker Engine or Docker Desktop with Compose v2 supporting
`up --wait`, Python 3.12+ on the host, and internet access for the initial
image and dependency downloads. The application uses no API keys or external
AI providers. On macOS and Windows, start Docker Desktop first.

Extract the release zip, open a terminal in the extracted ToolGate directory
(the one containing `compose.yaml`), then run:

```sh
python3 -m scripts.setup_env
docker compose up --build --wait --wait-timeout 120
docker compose ps
```

On Windows, use `py -3 -m scripts.setup_env` if `python3` is unavailable.
The initial build time depends on download speed. The setup script creates
two independent random secrets in a private `.env`; it preserves a valid
existing file. Open [the console](http://127.0.0.1:8000/console) and sign in
with the value of `TOOLGATE_ADMIN_TOKEN` in that file. Keep it private.
The root URL redirects to the console. API reference: http://127.0.0.1:8000/docs.

Verify health:

```sh
curl http://127.0.0.1:8000/health
```

Expected HTTP 200 with `{"status":"up","opa":"up"}`. All five services should
be healthy. Only the gateway is published on the host loopback interface.

## Use the sample tools

Run the scripted agent in a second terminal:

```sh
docker compose exec -T gateway python -m gateway.smoke
docker compose exec -T gateway python -m gateway.demo
```

The demo reads a normal invoice, follows a deliberately untrusted note in
a second invoice, blocks the attempted email to an outside address and
holds an internal invoice email for approval. No real email is sent.

In the console, open **Decision log** and filter by
`email.external_recipient`. The external email must be denied with
`not_executed`. Open **Approvals**, review the internal request, enter a
reason and approve or reject it. Requests expire after five minutes.
The agent polls its status and calls the execution endpoint once approved.

To verify approval and execution automatically in this synthetic environment:

```sh
docker compose exec -T gateway python -m gateway.demo --exercise-approval
```

It verifies that the reviewed request executes once and a duplicate execution
is rejected. The demo prints request IDs for correlation with the console.

## Developer integration

Keep the signing key with a trusted local issuer. Issue a short-lived token
for the configured sample identity (POSIX shell):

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

In PowerShell, load the two variables from your `.env` into the process
environment privately and use `curl.exe` or the interactive API reference.
Never print or share credentials. The built-in issuer signs HMAC credentials
with agent, user, audience and an expiry of at most one hour.

HTTP calls use `POST /tools/call` with a bearer token, task ID, tool name and
arguments. JSON-RPC uses `POST /rpc`, the bearer token and `X-Task-Id` header:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"read_invoice","arguments":{"invoice_id":"INV-001"}}}
```

Both routes use the same authorization path. A decision includes a request
ID, outcome, matched rule, reason and execution status. HTTP policy denials
return 403, unavailable OPA returns 503, and invalid inputs return 422.
JSON-RPC returns the decision in its result (protocol errors use its error
field). A pending approval includes a status URL. Poll
`GET /requests/{request_id}` and call `POST /requests/{request_id}/execute`
with the original agent credential when approved. The administrator can
review via the console or `POST /admin/approvals/{request_id}` using the
administrator credential and `{"approved":true,"reason":"Reviewed"}`.

## Configure

| File or setting | Purpose |
|---|---|
| `.env` | Private signing key and administrator token. Never distribute. |
| `TOOLGATE_PORT` | Optional host port in .env (default 8000). |
| `config/tasks.json` | Trusted agent/user bindings and tool scope. Rebuild after edits. |
| `policies/authz.rego` | Initial Rego policy for a fresh database. Manage subsequent versions in the console. |
| `policies/data.json` | Per-agent/tool limits per UTC minute. Rebuild and restart the gateway and OPA after edits. |
| `fixtures/files.json` | Synthetic file path-to-text mapping. |
| `fixtures/invoices.json` | Synthetic invoice records keyed by invoice ID. |

To add reviewer-provided sample data, add a new key such as
`"finance/reviewer.txt": "Synthetic review record"` to the files JSON.
For invoices add a record with matching key and invoice_id (e.g. INV-003),
positive amount, recipient and note. Keep existing demo records if running
the automated demo. Restart the mock services with
`docker compose restart files invoices`. These tools read JSON fixtures,
never arbitrary host files. New records remain subject to the same policy.
Email and invoice issuance simulate side effects.

To change policy, use the console editor. See the
[policy authoring guide](docs/policy-authoring.md) for five worked examples.
Policy comparisons use up to 200 recent recorded calls. Publishing requires
a successful test of the exact draft against the active version. Rollback
creates a new version from a previous source. Redacted fields cannot be
accurately replayed. Dry-run executes registered policy-denied/held calls
while retaining identity and OPA availability checks. Use only with mocks,
then restore enforcement.

## Tests and evidence

Install Python development dependencies in a virtual environment if you
want to run host tests:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python -m unittest discover -s tests -v
```

Run the end-to-end suite on a fresh synthetic stack in enforce mode:

```sh
docker compose run --rm --no-deps opa test /policies
docker compose exec -T gateway python -m gateway.smoke
docker compose exec -T gateway python -m gateway.demo --exercise-approval
docker compose exec -T gateway python -m gateway.console_smoke
sh scripts/verify_day4.sh
```

The last script intentionally stops OPA and verifies fail-closed behavior
in both modes, recovery, and rate limiting. It adds synthetic records and
an approval request. Use a fresh test stack and the original policy.
GitHub Actions runs the same checks. On Windows, use Git Bash or WSL for
the shell test script.

Export decision metadata, excluding tool arguments and credentials:

```sh
docker compose exec -T gateway python -m gateway.export_decisions > decisions.json
```

Authorization decisions include agent/user IDs, task, rule, outcome, mode,
policy version, reason and execution status. Invalid credentials and malformed
requests are rejected before a policy decision exists. Approval events are
stored separately. Do not export real sensitive records without review.

## Troubleshoot

| Symptom | What to do |
|---|---|
| Docker daemon unreachable | Start Docker Desktop and wait for `docker info` to succeed. |
| Missing credentials | Run the setup script. If an existing .env is incomplete, add missing independent secrets (at least 32 bytes) without replacing working keys. |
| Port already occupied | Set `TOOLGATE_PORT=8010` in .env, recreate the stack, and open port 8010. Internal service port remains 8000. |
| OPA unavailable / HTTP 503 | Run `docker compose ps`, then `docker compose logs --tail=50 opa gateway`. Restart OPA with `docker compose start opa`. |
| Login fails | Use the admin token, rather than the signing key or agent token. |
| Policy test has no calls | Run the smoke/demo first and retry the draft. |
| Unexpected rate denial | Wait for the next UTC minute. Rate counters include denied calls and approval rechecks. |
| Approval expired | Submit a new tool call and review it within five minutes. |

## Stop and uninstall

`docker compose down` stops/removes containers and preserves the decision
volume. To uninstall and permanently remove the local database, export any
required decision records first, then run `docker compose down --volumes`.
Delete the extracted application folder and its private .env when no longer
needed. Docker images can remain cached for other projects.

## Security boundary

ToolGate is a single-instance local evaluation product. It uses synthetic
tools and local data. The shared signing key must stay with the issuer.
There is no full identity provider, TLS termination, production high
availability, tamper-proof remote audit storage or guaranteed production
network isolation. The client-supplied sensitivity flag is a demo convention;
real deployments must classify sensitive content at a trusted boundary.
See [architecture](docs/architecture.md) for more details and
[CHANGELOG](CHANGELOG.md) for release history.
