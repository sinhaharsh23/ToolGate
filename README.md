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
