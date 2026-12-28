# ToolGate architecture

The gateway accepts a signed agent credential and a task identifier. It verifies
the credential and looks up the task in an administrator-controlled registry.
The registry supplies the task scope and binds it to the agent and user.

The gateway sends this trusted context and the requested arguments to OPA.
Only an explicit allow decision reaches the registered file service. Denials
and policy service failures are recorded in SQLite before returning to the
caller. An audit write failure prevents execution.

The file service contains synthetic records. It never opens paths supplied by
the caller. Compose exposes only the gateway on the host loopback interface.
OPA and the file service are reachable on the internal Compose network.

## Current limitations

The signed development credential uses a shared HMAC key. Anyone holding that
key can issue credentials, so it must remain with a trusted issuer. Separate
issuer credentials and stronger service isolation are needed for deployment
outside a trusted local environment.

The HTTP and JSON-RPC entry points share the authorization and audit path.
The subsequent sections describe approvals and policy management.

## Day 2 approval and policy behavior

The gateway reserves a rate counter transactionally before asking OPA. Rego
checks the assigned task scope, agent and user, tool arguments, UTC time window
and per-tool rate limit. Counters include denied attempts and approval
rechecks. The policy defaults to deny.

A review stores the original arguments in SQLite with a five-minute deadline.
Only the administrator API can approve or reject it. The owning agent may
claim an approved request once. The gateway rechecks the current task and
policy before sending the saved arguments to the tool. Expired and rejected
requests cannot execute. Approval events are stored separately from decisions.

An execution claim is never automatically retried after a crash. A request
left in `executing` needs investigation because the upstream service may
already have performed the action. The mock services have no external effects.

The administrator token is for the local API and must be kept separate from
agent credentials. Pending approval arguments are stored in the local database
for review and execution. Restrict access to the database volume. Recorded
policy contexts redact common secret fields and email bodies, but arbitrary
sensitive fields require additional classification before real deployment.

The `contains_invoice` field is supplied by the scripted client in this
synthetic scenario. A production integration must classify sensitive content
at a trusted boundary. External recipients are denied regardless of that field.

## Day 3 console and policy management

The browser uses an HTTP-only, same-site session cookie and a CSRF token for
changes. The administrator token remains separate from agent credentials.
Server-sent events deliver new decision records to signed-in sessions.

The gateway owns the private OPA instance. It restores the active policy from
SQLite after an OPA restart. Policy drafts are checked and evaluated with the
OPA CLI in a temporary directory with restricted capabilities and timeouts.
Publishing and evaluation are serialized within the single gateway process.
Multiple gateway replicas are outside the current deployment model.

Policy comparisons use redacted recorded context and cover the most recent
200 calls. Policy administrators must review changes involving redacted fields
separately. Dry-run can execute policy-denied actions and is intended for
synthetic services during this evaluation.

## Day 4 hardening

First-run setup creates separate random signing and administrator keys.
Only the gateway receives the keys. The application rejects invalid or
identical credentials at startup. Container capabilities are dropped and
privilege escalation is disabled. The gateway image uses a non-root user.

Request bodies have a 128 KiB limit, and tool arguments are checked against
the registered schema before evaluation. Valid decisions are written to
SQLite before dispatch. Validation errors omit submitted values. Rate
reservations from previous windows are removed as new reservations arrive.

The service health endpoint reports degraded status when OPA is down.
Policy-service errors block execution even in dry-run. Docker health checks
detect service readiness, and the integration script tests an actual OPA
stop and restart. The published port remains loopback-only.

This is a single-instance local evaluation system. It does not provide TLS,
a full identity provider, tamper-proof external audit storage or production
network isolation. Do not attach real tools without additional security
review. The mock tools do not open host files or send real messages.
