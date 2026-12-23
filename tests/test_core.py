import tempfile
import unittest
from pathlib import Path

from gateway.identity import Identity, InvalidIdentity, issue_token, verify_token
from gateway.mock_files import read_file
from gateway.policy import Decision, PolicyUnavailable
from gateway.service import Gateway
from gateway.store import DecisionStore

KEY = b"test-only-key-with-at-least-32-bytes"


class StubPolicy:
    def __init__(self, decision):
        self.decision = decision
        self.context = None

    def evaluate(self, context):
        self.context = context
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


class IdentityTests(unittest.TestCase):
    def test_token_round_trip(self):
        identity = Identity("finance-agent", "finance-user")
        self.assertEqual(verify_token(issue_token(identity, KEY), KEY), identity)

    def test_modified_token_is_rejected(self):
        token = issue_token(Identity("finance-agent", "finance-user"), KEY)
        with self.assertRaises(InvalidIdentity):
            verify_token("x" + token, KEY)

    def test_wrong_key_is_rejected(self):
        token = issue_token(Identity("finance-agent", "finance-user"), KEY)
        with self.assertRaises(InvalidIdentity):
            verify_token(token, b"another-test-key-with-at-least-32-bytes")

    def test_malformed_token_is_rejected(self):
        with self.assertRaises(InvalidIdentity):
            verify_token("not-a-token", KEY)


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = DecisionStore(str(Path(self.temp.name) / "audit.sqlite"))
        self.identity = Identity("finance-agent", "finance-user")
        self.tasks = {"summary": {
            "agent_id": "finance-agent",
            "user_id": "finance-user",
            "scope": ["read_file"],
        }}
        self.calls = []

        def tool(arguments):
            self.calls.append(arguments)
            return read_file(arguments)

        self.tool = tool
        self.policy = StubPolicy(Decision("allow", "files.finance_read", "Allowed."))
        self.gateway = Gateway(self.policy, self.store, self.tasks, {"read_file": self.tool})

    def test_allowed_call_is_recorded_and_executed(self):
        result = self.gateway.call(self.identity, "summary", "read_file",
                                   {"path": "finance/summary.txt"})
        self.assertEqual(result["status"], "executed")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.store.recent()[0]["execution_status"], "executed")
        self.assertEqual(self.policy.context["task"]["scope"], ["read_file"])

    def test_denied_call_never_reaches_tool(self):
        self.policy.decision = Decision("deny", "files.private", "Denied.")
        result = self.gateway.call(self.identity, "summary", "read_file",
                                   {"path": "legal/contract.txt"})
        self.assertEqual(result["status"], "denied")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.recent()[0]["rule_id"], "files.private")

    def test_unassigned_identity_is_denied_before_policy(self):
        result = self.gateway.call(Identity("other", "finance-user"), "summary", "read_file", {})
        self.assertEqual(result["rule_id"], "identity.task_mismatch")
        self.assertIsNone(self.policy.context)

    def test_unknown_tool_is_denied(self):
        result = self.gateway.call(self.identity, "summary", "unknown", {})
        self.assertEqual(result["rule_id"], "tool.unknown")
        self.assertEqual(self.calls, [])

    def test_opa_failure_blocks_execution(self):
        self.policy.decision = PolicyUnavailable("offline")
        result = self.gateway.call(self.identity, "summary", "read_file", {})
        self.assertEqual(result["rule_id"], "system.opa_unavailable")
        self.assertEqual(self.calls, [])

    def test_approval_does_not_execute(self):
        self.policy.decision = Decision("needs_approval", "files.review", "Review required.")
        result = self.gateway.call(self.identity, "summary", "read_file", {})
        self.assertEqual(result["status"], "pending_approval")
        self.assertEqual(self.calls, [])

    def test_tool_failure_is_recorded(self):
        result = self.gateway.call(self.identity, "summary", "read_file", {"path": "missing"})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.store.recent()[0]["execution_status"], "failed")
