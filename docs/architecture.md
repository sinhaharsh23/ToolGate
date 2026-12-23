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
