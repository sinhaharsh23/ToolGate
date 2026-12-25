# ToolGate

ToolGate is a policy gateway for AI agent tool calls. This initial version
supports a signed development identity, a trusted task registry, one synthetic
file tool, OPA authorization and SQLite decision records.

## Development status

Day 1 foundation only. The console, approval queue, additional tools, policy
publishing, rate limits and release packaging are still in development.

## Start with Docker

Install Docker with Compose. Copy `.env.example` to `.env` and set
`TOOLGATE_SIGNING_KEY` to a randomly generated secret of at least 32 bytes.
Start the services with `docker compose up --build`. The gateway listens on
http://127.0.0.1:8000 and its API documentation is at /docs.

OPA is only available inside the Compose network. Requests fail closed when
OPA is unavailable. This development configuration is intended for local use.

## Local tests

Run `python3 -m unittest discover -s tests -v` for the dependency-free core tests.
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
email is sent and no real invoice is issued. Set a separate
`TOOLGATE_ADMIN_TOKEN` in `.env` to enable the administrator approval API.
Generate both values with a cryptographically random generator and keep the
file private. For a new local installation, create it with:

```sh
python3 -c 'import secrets; print("TOOLGATE_SIGNING_KEY=" + secrets.token_hex(32)); print("TOOLGATE_ADMIN_TOKEN=" + secrets.token_hex(32))' > .env
```

This command replaces `.env`. If you already have one, preserve your existing
key and add only the missing administrator token.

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
the separate `TOOLGATE_ADMIN_TOKEN` from your local `.env`. If it is missing,
generate a random token, add it to `.env`, and recreate the gateway container.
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
