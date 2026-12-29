# Final demonstration outline (5–8 minutes)

Record the clean release installation, then demonstrate real requests through
the gateway. Keep the admin token and signing key off screen. Use synthetic
data only. The following is a suggested running order.

| Time | Show and explain |
|---|---|
| 0:00–0:40 | ToolGate's purpose, trusted identity/task context and OPA policy decision. |
| 0:40–1:40 | Extract the release, run setup and Compose, show five healthy services. |
| 1:40–2:50 | Run the smoke and injected demo; show allowed invoice access and denied external email in the log. |
| 2:50–3:40 | Show the approval queue, review the synthetic internal invoice email and check execution with the automated test. |
| 3:40–4:40 | Narrow the finance file path to finance/invoice-, show the allow-to-deny comparison, publish and roll back. |
| 4:40–5:30 | Show dry-run behavior and restore enforce; stop OPA, demonstrate HTTP 503, then restart. |
| 5:30–6:20 | Show tests, recorded decision export, README, versioned zip and uninstall instructions. |

Use the actual commands in README. Capture a separate synthetic installation
if possible, so unrelated project data is not on screen.
