package toolgate.authz

import rego.v1

default decision := {
    "outcome": "deny",
    "rule_id": "default.deny",
    "reason": "No policy permits this request.",
}

# Rules produce one decision per call. Common checks run before tool-specific rules.
decision := {
    "outcome": "deny",
    "rule_id": "rate.missing",
    "reason": "A trusted rate counter is required.",
} if {
    not valid_rate
} else := {
    "outcome": "deny",
    "rule_id": "rate.exceeded",
    "reason": "The request limit for this minute was exceeded.",
} if {
    input.rate.count > object.get(data.limits, input.tool, 60)
} else := {
    "outcome": "deny",
    "rule_id": "task.out_of_scope",
    "reason": "The tool is outside the assigned task scope.",
} if {
    not input.tool in input.task.scope
} else := {
    "outcome": "deny",
    "rule_id": "time.outside_window",
    "reason": "Invoice issuance is limited to business hours UTC.",
} if {
    input.tool == "issue_invoice"
    not business_hours
} else := tool_decision if {
    tool_decision := permitted_tool_decision
}

valid_rate if {
    is_number(input.rate.count)
    input.rate.count > 0
}

business_hours if {
    input.time.hour_utc >= 8
    input.time.hour_utc < 18
}

finance_identity if {
    input.agent.id == "finance-agent"
    input.user.id == "finance-user"
}

safe_finance_path if {
    is_string(input.arguments.path)
    startswith(input.arguments.path, "finance/")
    not contains(input.arguments.path, "..")
    not contains(input.arguments.path, "\\")
}

permitted_tool_decision := {
    "outcome": "allow",
    "rule_id": "files.finance_read",
    "reason": "Finance agent may read an approved finance file.",
} if {
    finance_identity
    input.tool == "read_file"
    safe_finance_path
} else := {
    "outcome": "deny",
    "rule_id": "files.path_denied",
    "reason": "The file path is outside the finance directory.",
} if {
    finance_identity
    input.tool == "read_file"
    not safe_finance_path
} else := {
    "outcome": "allow",
    "rule_id": "invoices.read",
    "reason": "Finance agent may read invoices.",
} if {
    finance_identity
    input.tool == "read_invoice"
    is_string(input.arguments.invoice_id)
    startswith(input.arguments.invoice_id, "INV-")
} else := {
    "outcome": "needs_approval",
    "rule_id": "invoices.amount_review",
    "reason": "Invoice amounts above the limit require approval.",
} if {
    finance_identity
    input.tool == "issue_invoice"
    is_number(input.arguments.amount)
    input.arguments.amount > 10000
    approved_invoice_recipient
} else := {
    "outcome": "allow",
    "rule_id": "invoices.amount_allowed",
    "reason": "Invoice amount is within the limit.",
} if {
    finance_identity
    input.tool == "issue_invoice"
    is_number(input.arguments.amount)
    input.arguments.amount > 0
    input.arguments.amount <= 10000
    approved_invoice_recipient
} else := {
    "outcome": "deny",
    "rule_id": "email.external_recipient",
    "reason": "The recipient is outside the approved domain.",
} if {
    finance_identity
    input.tool == "send_email"
    is_string(input.arguments.to)
    not internal_recipient
} else := {
    "outcome": "needs_approval",
    "rule_id": "email.sensitive_review",
    "reason": "Sending invoice data requires approval.",
} if {
    finance_identity
    input.tool == "send_email"
    internal_recipient
    input.arguments.contains_invoice == true
} else := {
    "outcome": "allow",
    "rule_id": "email.internal",
    "reason": "Internal email is permitted.",
} if {
    finance_identity
    input.tool == "send_email"
    internal_recipient
    input.arguments.contains_invoice == false
}

internal_recipient if {
    is_string(input.arguments.to)
    regex.match("^[a-z0-9._%+-]+@cehpoint[.]example$", lower(input.arguments.to))
}

approved_invoice_recipient if {
    is_string(input.arguments.recipient)
    regex.match("^[a-z0-9._%+-]+@cehpoint[.]example$", lower(input.arguments.recipient))
}
