"""Exercise console administration against the running Compose stack."""
import os

from gateway.demo import call, request
from gateway.identity import Identity, issue_token


def main():
    admin = os.environ["TOOLGATE_ADMIN_TOKEN"]
    agent = issue_token(Identity("finance-agent", "finance-user"),
                        os.environ["TOOLGATE_SIGNING_KEY"].encode())
    status, overview = request("/console/overview", admin)
    assert status == 200 and overview["opa"] == "up", (status, overview)
    status, policies = request("/console/policies", admin)
    assert status == 200, (status, policies)
    source = policies["active"]["source"]
    original_version = policies["active"]["version"]
    assert "files.finance_read" in source
    draft = source.replace("files.finance_read", "files.finance_read_reviewed")
    status, comparison = request("/console/policies/test", admin, {"source": draft})
    assert status == 200 and comparison["tested"] > 0, (status, comparison)
    assert any(c["proposed"]["rule_id"] == "files.finance_read_reviewed"
               for c in comparison["changes"]), comparison
    status, published = request("/console/policies/publish", admin, {
        "source": draft, "test_id": comparison["test_id"], "note": "CI policy review.",
    })
    assert status == 200 and published["version"] > original_version, (status, published)
    status, result = call(agent, "read_file", {"path": "finance/summary.txt"})
    assert status == 200 and result["rule_id"] == "files.finance_read_reviewed", (status, result)
    status, rollback = request("/console/policies/rollback", admin, {"version": original_version})
    assert status == 200 and rollback["version"] > published["version"], (status, rollback)
    status, _ = request("/console/mode", admin, {"mode": "dry-run"})
    assert status == 200
    try:
        status, result = call(agent, "read_file", {"path": "legal/contract.txt"})
        assert status == 200 and result["decision"] == "deny" and result["mode"] == "dry-run", (status, result)
    finally:
        request("/console/mode", admin, {"mode": "enforce"})
    status, logs = request("/console/decisions?q=files.path_denied", admin)
    assert status == 200 and logs["decisions"], (status, logs)
    print("PASS: console policy comparison, publish, rollback, dry-run and search")


if __name__ == "__main__":
    main()
