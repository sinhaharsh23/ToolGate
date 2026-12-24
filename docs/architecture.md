# Day 1 architecture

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

The current API is the initial HTTP entry point. JSON-RPC, persistent approvals,
the console, policy publishing, rate limits and the other mock services remain
scheduled for later days. A needs-approval decision is held without execution
until the approval lifecycle is implemented.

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
