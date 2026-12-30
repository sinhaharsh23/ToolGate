# Hosted evaluation only

This branch packages the same gateway, Rego engine and synthetic tool servers in
one container for a single-service hosting platform. Only the gateway listens
on the public port; OPA and tools listen on loopback. The original Compose
bundle remains the recommended full installation.

Deploy using Dockerfile.hosted, set two different random secrets of at least
32 bytes as TOOLGATE_ADMIN_TOKEN and TOOLGATE_SIGNING_KEY, and use /health as
the health check. The host must terminate HTTPS and control forwarded proxy
headers; do not expose this container directly to untrusted proxy headers.
The public console is /console; share the separate demo administrator token
privately with authorized reviewers, never in a public repository or URL.

A successful first start runs the synthetic demo. The free host's ephemeral
filesystem may reset the audit trail and policy changes after restart/sleep.
Do not use this hosted evaluation for real accounts, real files, or production
workloads. For durable logs and reproducible testing, install the original
Docker Compose release.
