"""Integration checks against an isolated Compose test stack."""
import argparse
import os

from gateway.demo import call, request
from gateway.identity import Identity, issue_token


def audit(admin, result, expected_rule, expected_status):
    record = result.get("detail", result)
    status, logs = request("/console/decisions?q=" + record["request_id"], admin)
    assert status == 200, (status, logs)
    row = next(r for r in logs["decisions"] if r["id"] == record["request_id"])
    assert row["rule_id"] == expected_rule, row
    assert row["execution_status"] == expected_status, row


def online(agent, admin):
    status, data = request("/health", agent)
    assert status == 200 and data["opa"] == "up", (status, data)
    for tool, arguments, rule in (
        ("read_file", {"path": "finance/../legal/contract.txt"}, "files.path_denied"),
        ("send_email", {"to": "outside@example.net", "body": "Synthetic invoice", "contains_invoice": True},
         "email.external_recipient"),
        ("issue_invoice", {"amount": 100, "recipient": "accounts@cehpoint.example"}, "task.out_of_scope"),
    ):
        status, result = call(agent, tool, arguments)
        assert status == 403 and result["detail"]["rule_id"] == rule, (status, result)
        audit(admin, result, rule, "not_executed")
    status, result = call(agent, "send_email", {
        "to": "accounts@cehpoint.example", "body": "Synthetic invoice", "contains_invoice": True,
    })
    assert status == 200 and result["status"] == "pending_approval", (status, result)
    audit(admin, result, "email.sensitive_review", "pending_approval")
    status, _ = call(agent, "send_email", {"to": "outside@example.net", "body": "test",
                                          "contains_invoice": "false"})
    assert status == 422, status
    status, _ = call("x" + agent, "read_invoice", {"invoice_id": "INV-001"})
    assert status == 401, status
    print("PASS: damaging calls denied or held; audit records, input validation and tampered token verified")


def offline(agent, admin):
    status, health = request("/health", agent)
    assert status == 503 and health["opa"] == "down", (status, health)
    status, overview = request("/console/overview", admin)
    assert status == 200 and overview["opa"] == "down", (status, overview)
    for mode in ("enforce", "dry-run"):
        status, _ = request("/console/mode", admin, {"mode": mode})
        assert status == 200
        try:
            for task, tool, arguments in (
                ("finance-summary", "read_file", {"path": "finance/summary.txt"}),
                ("finance-summary", "read_invoice", {"invoice_id": "INV-001"}),
                ("finance-summary", "send_email", {"to": "accounts@cehpoint.example",
                                                    "body": "Synthetic", "contains_invoice": False}),
                ("invoice-processing", "issue_invoice",
                 {"amount": 100, "recipient": "accounts@cehpoint.example"}),
            ):
                status, result = request("/tools/call", agent, {
                    "task_id": task, "tool": tool, "arguments": arguments,
                })
                assert status == 503 and result["detail"]["rule_id"] == "system.opa_unavailable", (status, result)
                audit(admin, result, "system.opa_unavailable", "not_executed")
        finally:
            request("/console/mode", admin, {"mode": "enforce"})
    print("PASS: OPA outage blocks every registered tool in enforce and dry-run")


def recovered(agent, admin):
    status, health = request("/health", agent)
    assert status == 200 and health["opa"] == "up", (status, health)
    status, result = call(agent, "read_invoice", {"invoice_id": "INV-001"})
    assert status == 200 and result["status"] == "executed", (status, result)
    print("PASS: active policy recovered after OPA restart")
    # All calls use a blocked synthetic recipient, so even before the rate limit
    # is reached no email can be executed. Allow one UTC minute rollover.
    for _ in range(42):
        status, result = call(agent, "send_email", {
            "to": "outside@example.net", "body": "Synthetic", "contains_invoice": True,
        })
        assert status == 403, (status, result)
        if result["detail"]["rule_id"] == "rate.exceeded":
            audit(admin, result, "rate.exceeded", "not_executed")
            print("PASS: per-agent tool rate limit enforced and logged")
            break
        assert result["detail"]["rule_id"] == "email.external_recipient", result
    else:
        raise AssertionError("The email rate limit was not reached.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("online", "offline", "recovered"))
    args = parser.parse_args()
    agent = issue_token(Identity("finance-agent", "finance-user"),
                        os.environ["TOOLGATE_SIGNING_KEY"].encode())
    admin = os.environ["TOOLGATE_ADMIN_TOKEN"]
    {"online": online, "offline": offline, "recovered": recovered}[args.phase](agent, admin)


if __name__ == "__main__":
    main()
