package toolgate.authz

import rego.v1

default decision := {
    "outcome": "deny",
    "rule_id": "default.deny",
    "reason": "No policy permits this request.",
}

decision := {
    "outcome": "allow",
    "rule_id": "files.finance_read",
    "reason": "Finance agent may read an approved finance file.",
} if {
    input.agent.id == "finance-agent"
    input.user.id == "finance-user"
    input.tool == "read_file"
    "read_file" in input.task.scope
    is_string(input.arguments.path)
    startswith(input.arguments.path, "finance/")
    not contains(input.arguments.path, "..")
    not contains(input.arguments.path, "\\")
}
