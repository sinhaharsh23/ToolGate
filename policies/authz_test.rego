package toolgate.authz_test

import rego.v1
import data.toolgate.authz

valid := {
    "agent": {"id": "finance-agent"},
    "user": {"id": "finance-user"},
    "task": {"scope": ["read_file"]},
    "tool": "read_file",
    "arguments": {"path": "finance/summary.txt"},
}

test_finance_read_allowed if {
    authz.decision.outcome == "allow" with input as valid
}

test_other_agent_denied if {
    request := object.union(valid, {"agent": {"id": "other-agent"}})
    authz.decision.outcome == "deny" with input as request
}

test_other_user_denied if {
    request := object.union(valid, {"user": {"id": "other-user"}})
    authz.decision.outcome == "deny" with input as request
}

test_private_path_denied if {
    request := object.union(valid, {"arguments": {"path": "legal/contract.txt"}})
    authz.decision.outcome == "deny" with input as request
}

test_traversal_denied if {
    request := object.union(valid, {"arguments": {"path": "finance/../legal/contract.txt"}})
    authz.decision.outcome == "deny" with input as request
}
