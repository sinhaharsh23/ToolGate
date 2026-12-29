# Policy authoring guide

ToolGate uses Rego v1 in package `toolgate.authz`. OPA receives a trusted
request context constructed by the gateway. Identity and task scope come
from a verified credential and the task registry. The tool arguments come
from the agent and are validated, but remain untrusted. The gateway also
supplies UTC hour and the current per-agent/tool request count.

## Decision contract

A policy must produce exactly one decision at
`data.toolgate.authz.decision` containing `outcome` (allow, deny, or
needs_approval), `rule_id` and `reason`. Default to deny. Keep rule IDs stable
and reasons meaningful. Common checks precede tool-specific rules using an
ordered else chain. A policy editor draft must use the same package.

The following examples are based on the shipped policy. Each describes a
small independent change to the original source. Restore the original
version between examples. Test with the synthetic tools in enforce mode.

### 1. Restrict tool scope

The registry binds finance-summary to read_file, read_invoice and send_email.
This common rule blocks every tool outside the trusted scope:

```rego
not input.tool in input.task.scope
```

Try issuing an invoice with finance-summary. Expect deny,
`task.out_of_scope`. To add a legitimate task, create a new ID in
`config/tasks.json` with the agent_id, user_id and allowed tool names, then
rebuild. Do not trust a caller-supplied scope. The policy must also allow the
tool for the identity.

### 2. Restrict finance file paths

The original helper checks the finance prefix and rejects traversal strings.

```rego
safe_finance_path if {
    is_string(input.arguments.path)
    startswith(input.arguments.path, "finance/")
    not contains(input.arguments.path, "..")
    not contains(input.arguments.path, "\\")
}
```

To narrow access, replace the prefix check with
`input.arguments.path == "finance/summary.txt"`. Before publishing, record
calls to both finance fixture paths. The editor should show
finance/invoice-001.txt changing from allow to deny. A legal path stays denied.

### 3. Restrict email recipients

The original helper allows only the synthetic internal domain:

```rego
internal_recipient if {
    is_string(input.arguments.to)
    regex.match("^[a-z0-9._%+-]+@cehpoint[.]example$", lower(input.arguments.to))
}
```

For an exact recipient allowlist, replace the regex line with
`lower(input.arguments.to) == "accounts@cehpoint.example"`.
External addresses are denied by `email.external_recipient`. Internal
invoice messages are still held by `email.sensitive_review`.
Run the demo, then test the draft against recorded calls.

### 4. Lower the invoice approval threshold

In the two issue-invoice branches, change both occurrences of 10000
to 5000. Maintain the complementary comparisons:

```rego
input.arguments.amount > 5000
```

and

```rego
input.arguments.amount <= 5000
```

Amounts must be positive and the recipient must be approved. A permitted
6000 invoice now requires approval. A 4000 invoice remains allowed during
business hours. Use the invoice-processing task, and verify the amount
and recipient in the queue before approving.

### 5. Adjust business hours and rate limits

The current business-hours helper is:

```rego
business_hours if {
    input.time.hour_utc >= 8
    input.time.hour_utc < 18
}
```

Change the closing hour to 16 to restrict issuance to 08:00–16:00 UTC.
Calls outside the window match `time.outside_window`. The rate guard is
applied first. In policies/data.json, lower send_email from 20 to 10
to restrict requests per agent per minute. Rebuild/restart gateway and OPA
after data changes. Rate attempts count even when denied, and approval rechecks
also consume a count. To test temporal behavior deterministically, adjust
the matching Rego unit test inputs and run the policy tests.

## Test, publish, and roll back

1. Run the smoke and demo so the log contains representative calls.
2. In Policy editor, edit the original Rego source and click Test draft.
3. Review each changed outcome or rule. A passing comparison is not proof
   of safety for unrecorded inputs. Email bodies and common secret fields
   are redacted in replay; inspect policies depending on those fields manually.
4. Run the Rego tests for source changes; extend tests for new rules.
5. Enter a change summary and publish the tested draft.
6. Verify new calls and search the log for the matched rule.
7. Use Rollback on a previous version if results are unexpected.
   Rollback creates a new version and retains history.

Dry-run is useful for comparing outcomes on mock tools, but executes calls
that enforcement would deny or hold. Keep enforcement on for normal use.
OPA failure always blocks tool execution. The administrator is responsible
for the policy and the trusted task registry.
