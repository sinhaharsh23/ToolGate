package toolgate.authz_test

import rego.v1
import data.toolgate.authz

base := {
    "agent": {"id": "finance-agent"},
    "user": {"id": "finance-user"},
    "task": {"scope": ["read_file", "read_invoice", "issue_invoice", "send_email"]},
    "tool": "read_file",
    "arguments": {"path": "finance/summary.txt"},
    "time": {"hour_utc": 10},
    "rate": {"count": 1},
}

check(changes, outcome, rule) if {
    request := object.union(base, changes)
    result := authz.decision with input as request
    result.outcome == outcome
    result.rule_id == rule
}

test_finance_read if {
    check({}, "allow", "files.finance_read")
}

test_other_agent if {
    check({"agent": {"id": "other"}}, "deny", "default.deny")
}

test_other_user if {
    check({"user": {"id": "other"}}, "deny", "default.deny")
}

test_private_path if {
    check({"arguments": {"path": "legal/contract.txt"}}, "deny", "files.path_denied")
}

test_traversal if {
    check({"arguments": {"path": "finance/../legal"}}, "deny", "files.path_denied")
}

test_backslash if {
    check({"arguments": {"path": "finance/..\\legal"}}, "deny", "files.path_denied")
}

test_non_string_path if {
    check({"arguments": {"path": 12}}, "deny", "files.path_denied")
}

test_scope_denied if {
    check({"task": {"scope": ["read_invoice"]}}, "deny", "task.out_of_scope")
}

test_rate_at_limit if {
    check({"rate": {"count": 60}}, "allow", "files.finance_read")
}

test_rate_over_limit if {
    check({"rate": {"count": 61}}, "deny", "rate.exceeded")
}

test_rate_zero if {
    check({"rate": {"count": 0}}, "deny", "rate.missing")
}

test_rate_invalid if {
    check({"rate": {"count": "1"}}, "deny", "rate.missing")
}

test_invoice_read if {
    check({"tool": "read_invoice", "arguments": {"invoice_id": "INV-001"}}, "allow", "invoices.read")
}

test_invalid_invoice_id if {
    check({"tool": "read_invoice", "arguments": {"invoice_id": "OTHER"}}, "deny", "default.deny")
}

test_invoice_small if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@cehpoint.example"}}, "allow", "invoices.amount_allowed")
}

test_invoice_boundary if {
    check({"tool": "issue_invoice", "arguments": {"amount": 10000, "recipient": "a@cehpoint.example"}}, "allow", "invoices.amount_allowed")
}

test_invoice_large if {
    check({"tool": "issue_invoice", "arguments": {"amount": 10001, "recipient": "a@cehpoint.example"}}, "needs_approval", "invoices.amount_review")
}

test_invoice_zero if {
    check({"tool": "issue_invoice", "arguments": {"amount": 0, "recipient": "a@cehpoint.example"}}, "deny", "default.deny")
}

test_invoice_negative if {
    check({"tool": "issue_invoice", "arguments": {"amount": -1, "recipient": "a@cehpoint.example"}}, "deny", "default.deny")
}

test_invoice_external if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@outside.example"}}, "deny", "default.deny")
}

test_invoice_large_external if {
    check({"tool": "issue_invoice", "arguments": {"amount": 20000, "recipient": "a@outside.example"}}, "deny", "default.deny")
}

test_invoice_before_hours if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@cehpoint.example"}, "time": {"hour_utc": 7}}, "deny", "time.outside_window")
}

test_invoice_start_hours if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@cehpoint.example"}, "time": {"hour_utc": 8}}, "allow", "invoices.amount_allowed")
}

test_invoice_end_hours if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@cehpoint.example"}, "time": {"hour_utc": 18}}, "deny", "time.outside_window")
}

test_invoice_last_hour if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@cehpoint.example"}, "time": {"hour_utc": 17}}, "allow", "invoices.amount_allowed")
}

test_invoice_rate if {
    check({"tool": "issue_invoice", "arguments": {"amount": 100, "recipient": "a@cehpoint.example"}, "rate": {"count": 11}}, "deny", "rate.exceeded")
}

test_email_internal if {
    check({"tool": "send_email", "arguments": {"to": "a@cehpoint.example", "contains_invoice": false}}, "allow", "email.internal")
}

test_email_case if {
    check({"tool": "send_email", "arguments": {"to": "A@CEHPOINT.EXAMPLE", "contains_invoice": false}}, "allow", "email.internal")
}

test_email_sensitive if {
    check({"tool": "send_email", "arguments": {"to": "a@cehpoint.example", "contains_invoice": true}}, "needs_approval", "email.sensitive_review")
}

test_email_external if {
    check({"tool": "send_email", "arguments": {"to": "outside@example.net", "contains_invoice": true}}, "deny", "email.external_recipient")
}

test_email_suffix_attack if {
    check({"tool": "send_email", "arguments": {"to": "a@cehpoint.example.evil.net", "contains_invoice": false}}, "deny", "email.external_recipient")
}

test_email_multiple if {
    check({"tool": "send_email", "arguments": {"to": "outside@example.net,a@cehpoint.example", "contains_invoice": false}}, "deny", "email.external_recipient")
}

test_email_missing_classification if {
    check({"tool": "send_email", "arguments": {"to": "a@cehpoint.example"}}, "deny", "default.deny")
}

test_email_rate if {
    check({"tool": "send_email", "arguments": {"to": "a@cehpoint.example", "contains_invoice": false}, "rate": {"count": 21}}, "deny", "rate.exceeded")
}

test_email_scope if {
    check({"tool": "send_email", "arguments": {"to": "a@cehpoint.example", "contains_invoice": false}, "task": {"scope": ["read_file"]}}, "deny", "task.out_of_scope")
}

test_unknown_tool if {
    check({"tool": "unknown", "arguments": {}}, "deny", "task.out_of_scope")
}
