import concurrent.futures
import json
import tempfile
import time
import unittest
from pathlib import Path

from gateway.identity import Identity
from gateway.policy import Decision, PolicyUnavailable
from gateway.service import Gateway
from gateway.store import DecisionStore


class ReviewPolicy:
    def __init__(self):
        self.result = Decision("needs_approval", "email.sensitive_review", "Review required.")

    def evaluate(self, context):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = DecisionStore(str(Path(self.temp.name) / "audit.sqlite"))
        self.identity = Identity("agent", "user")
        self.policy = ReviewPolicy()
        self.executed = []
        self.gateway = Gateway(self.policy, self.store,
                               {"task": {"agent_id": "agent", "user_id": "user", "scope": ["email"]}},
                               {"email": lambda args: self.executed.append(args) or {"ok": True}})
        self.result = self.gateway.call(self.identity, "task", "email", {"body": "private"})
        self.request_id = self.result["request_id"]

    def test_review_and_execute_once(self):
        self.assertEqual(self.result["status"], "pending_approval")
        self.assertEqual(self.executed, [])
        self.assertTrue(self.store.review(self.request_id, True, "Reviewed."))
        result = self.gateway.resume(self.identity, self.request_id)
        self.assertEqual(result["status"], "executed")
        self.assertIsNone(self.gateway.resume(self.identity, self.request_id))
        self.assertEqual(len(self.executed), 1)

    def test_rejection_cannot_execute(self):
        self.assertTrue(self.store.review(self.request_id, False, "Rejected."))
        self.assertIsNone(self.gateway.resume(self.identity, self.request_id))
        self.assertEqual(self.store.approval(self.request_id)["arguments"], "{}")

    def test_expired_request_cannot_be_reviewed(self):
        with self.store.connect() as connection:
            connection.execute("UPDATE approvals SET expires_at=? WHERE request_id=?",
                               (time.time() - 1, self.request_id))
        self.assertFalse(self.store.review(self.request_id, True, "Too late."))
        self.assertEqual(self.store.approval(self.request_id)["status"], "expired")

    def test_approved_request_expires(self):
        self.store.review(self.request_id, True, "Reviewed.")
        with self.store.connect() as connection:
            connection.execute("UPDATE approvals SET expires_at=? WHERE request_id=?",
                               (time.time() - 1, self.request_id))
        self.assertIsNone(self.gateway.resume(self.identity, self.request_id))
        self.assertEqual(self.executed, [])

    def test_other_identity_cannot_read_or_claim(self):
        other = Identity("other", "user")
        self.store.review(self.request_id, True, "Reviewed.")
        self.assertIsNone(self.gateway.request_status(other, self.request_id))
        self.assertIsNone(self.gateway.resume(other, self.request_id))

    def test_policy_failure_after_approval_blocks_execution(self):
        self.store.review(self.request_id, True, "Reviewed.")
        self.policy.result = PolicyUnavailable("offline")
        self.assertEqual(self.gateway.resume(self.identity, self.request_id)["status"], "blocked")
        self.assertEqual(self.executed, [])

    def test_changed_approval_rule_blocks_execution(self):
        self.store.review(self.request_id, True, "Reviewed.")
        self.policy.result = Decision("needs_approval", "new.rule", "New review.")
        self.assertEqual(self.gateway.resume(self.identity, self.request_id)["status"], "blocked")

    def test_concurrent_claim_executes_once(self):
        self.store.review(self.request_id, True, "Reviewed.")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.gateway.resume(self.identity, self.request_id), range(8)))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(len(self.executed), 1)

    def test_recorded_context_redacts_body(self):
        with self.store.connect() as connection:
            row = connection.execute("SELECT context FROM calls WHERE request_id=?",
                                     (self.request_id,)).fetchone()
        self.assertEqual(json.loads(row["context"])["arguments"]["body"], "[redacted]")

    def test_pending_queue_includes_review_details(self):
        self.assertEqual(self.store.pending()[0]["arguments"]["body"], "private")


class RateTests(unittest.TestCase):
    def test_concurrent_reservations_are_unique(self):
        with tempfile.TemporaryDirectory() as folder:
            store = DecisionStore(str(Path(folder) / "audit.sqlite"))
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                counts = list(pool.map(lambda _: store.reserve_rate("agent", "email", 120), range(30)))
            self.assertEqual(sorted(counts), list(range(1, 31)))

    def test_new_window_resets_counter(self):
        with tempfile.TemporaryDirectory() as folder:
            store = DecisionStore(str(Path(folder) / "audit.sqlite"))
            self.assertEqual(store.reserve_rate("agent", "email", 120), 1)
            self.assertEqual(store.reserve_rate("agent", "email", 121), 2)
            self.assertEqual(store.reserve_rate("agent", "email", 180), 1)
