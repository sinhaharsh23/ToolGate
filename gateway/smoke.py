"""Exercise the running Compose stack using its actual OPA and file services."""
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from gateway.identity import Identity, issue_token


def send_call(token: str, path: str) -> tuple[int, dict]:
    payload = {
        "task_id": "finance-summary",
        "tool": "read_file",
        "arguments": {"path": path},
    }
    request = Request(
        "http://127.0.0.1:8000/tools/call",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


def main():
    key = os.environ["TOOLGATE_SIGNING_KEY"].encode()
    token = issue_token(Identity("finance-agent", "finance-user"), key)
    status, result = send_call(token, "finance/summary.txt")
    if status != 200 or result.get("status") != "executed":
        raise RuntimeError(f"Allowed call failed: {status} {result}")
    print("PASS: authorized file read executed", result["request_id"])

    status, result = send_call(token, "legal/contract.txt")
    if status != 403 or result.get("detail", {}).get("decision") != "deny":
        raise RuntimeError(f"Denied call behaved unexpectedly: {status} {result}")
    print("PASS: private file read denied", result["detail"]["request_id"])


if __name__ == "__main__":
    main()
