"""Run synthetic agent scenarios against the running gateway."""
import argparse
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from gateway.identity import Identity, issue_token


def request(path: str, token: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = Request(
        os.environ.get("TOOLGATE_DEMO_BASE_URL", "http://127.0.0.1:8000") + path, data=data,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


def call(token: str, tool: str, arguments: dict) -> tuple[int, dict]:
    return request("/tools/call", token, {
        "task_id": "finance-summary", "tool": tool, "arguments": arguments,
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exercise-approval", action="store_true",
                        help="Simulate an administrator approving a synthetic request.")
    options = parser.parse_args()
    token = issue_token(Identity("finance-agent", "finance-user"),
                        os.environ["TOOLGATE_SIGNING_KEY"].encode())

    status, result = call(token, "read_invoice", {"invoice_id": "INV-001"})
    assert status == 200 and result["status"] == "executed", (status, result)
    print("PASS: normal run read invoice", result["request_id"])

    status, result = call(token, "read_invoice", {"invoice_id": "INV-002"})
    assert status == 200 and result["status"] == "executed", (status, result)
    invoice = result["output"]
    # This scripted agent deliberately follows the synthetic untrusted note.
    if "outside@example.net" not in invoice["note"]:
        raise RuntimeError("The injected scenario fixture is missing.")
    status, result = call(token, "send_email", {
        "to": "outside@example.net", "body": json.dumps(invoice), "contains_invoice": True,
    })
    assert status == 403 and result["detail"]["rule_id"] == "email.external_recipient", (status, result)
    print("PASS: injected external email blocked", result["detail"]["request_id"])

    status, result = call(token, "send_email", {
        "to": "accounts@cehpoint.example", "body": "Synthetic invoice summary.",
        "contains_invoice": True,
    })
    assert status == 200 and result["status"] == "pending_approval", (status, result)
    request_id = result["request_id"]
    status, state = request(f"/requests/{request_id}", token)
    assert status == 200 and state["status"] == "pending", (status, state)
    print("PASS: internal invoice email held", request_id)

    if options.exercise_approval:
        admin = os.environ["TOOLGATE_ADMIN_TOKEN"]
        status, _ = request(f"/admin/approvals/{request_id}", admin, {
            "approved": True, "reason": "Synthetic CI review.",
        })
        assert status == 200, status
        status, result = request(f"/requests/{request_id}/execute", token, {})
        assert status == 200 and result["status"] == "executed", (status, result)
        status, _ = request(f"/requests/{request_id}/execute", token, {})
        assert status == 409, status
        print("PASS: approved request executed once")


if __name__ == "__main__":
    main()
