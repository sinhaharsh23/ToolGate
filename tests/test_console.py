import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from gateway.console_store import ConsoleStore
from gateway.identity import Identity
from gateway.main import create_app
from gateway.managed_policy import DraftError, ManagedPolicy
from gateway.policy import Decision, PolicyUnavailable
from gateway.service import Gateway
from gateway.store import DecisionStore

ADMIN = "test-admin-token-with-at-least-32-characters"
KEY = "test-signing-key-with-at-least-32-characters"


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = DecisionStore(str(Path(folder.name) / "test.sqlite"))
        self.console = ConsoleStore(self.store, "package toolgate.authz")
        self.env = patch.dict(os.environ, {"TOOLGATE_SIGNING_KEY": KEY,
            "TOOLGATE_ADMIN_TOKEN": ADMIN, "TOOLGATE_DB": self.store.path})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.policy = patch("gateway.main.ManagedPolicy")
        self.policy.start()
        self.addCleanup(self.policy.stop)
        self.client = TestClient(create_app())
        self.addCleanup(self.client.close)

    def test_login_session_and_csrf(self):
        self.assertEqual(self.client.get("/console/overview").status_code, 401)
        response = self.client.post("/console/login", json={"token": ADMIN})
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        csrf = response.json()["csrf"]
        self.assertEqual(self.client.post("/console/mode", json={"mode": "dry-run"}).status_code, 403)
        response = self.client.post("/console/mode", json={"mode": "dry-run"},
                                    headers={"X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.console.setting("mode"), "dry-run")
        self.client.post("/console/logout", json={}, headers={"X-CSRF-Token": csrf})
        self.assertEqual(self.client.get("/console/overview").status_code, 401)

    def test_cross_origin_login_rejected(self):
        response = self.client.post("/console/login", json={"token": ADMIN},
                                    headers={"Origin": "https://other.example"})
        self.assertEqual(response.status_code, 403)

    def test_search_and_counts(self):
        class Deny:
            def evaluate(self, context):
                return Decision("deny", "test.denied", "Denied.")
        gateway = Gateway(Deny(), self.store,
                          {"task": {"agent_id": "a", "user_id": "u", "scope": ["read"]}},
                          {"read": lambda args: {}}, self.console)
        gateway.call(Identity("a", "u"), "task", "read", {})
        self.assertEqual(len(self.console.decisions({"q": "test.denied"})), 1)
        self.assertEqual(self.console.decisions({"q": "%"}), [])
        self.assertEqual(self.console.stats()["counts"]["deny"], 1)

    def test_dry_run_executes_denied_policy_but_never_on_outage(self):
        class Policy:
            decision = Decision("deny", "test.denied", "Denied.")
            def evaluate(self, context):
                if isinstance(self.decision, Exception):
                    raise self.decision
                return self.decision
        policy, calls = Policy(), []
        gateway = Gateway(policy, self.store,
                          {"task": {"agent_id": "a", "user_id": "u", "scope": ["read"]}},
                          {"read": lambda args: calls.append(args) or {}}, self.console)
        self.console.set_mode("dry-run")
        self.assertEqual(gateway.call(Identity("a", "u"), "task", "read", {})["status"], "executed")
        policy.decision = PolicyUnavailable("offline")
        self.assertEqual(gateway.call(Identity("a", "u"), "task", "read", {})["status"], "denied")
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.console.decisions({"mode": "dry-run"})[0]["outcome"], "deny")

    def test_publish_requires_exact_tested_source_and_version(self):
        policy = ManagedPolicy("http://opa", self.console, {})
        self.console.save_test("test-id", "draft", 1, {"tested": 1})
        with self.assertRaises(DraftError):
            policy.publish("different", "test-id", "Change")
        with patch.object(policy, "evaluate_sources", return_value=[]), patch.object(policy, "install"):
            self.assertEqual(policy.publish("draft", "test-id", "Change"), 2)
        with self.assertRaises(DraftError):
            policy.publish("draft", "test-id", "Change")

    def test_rollback_creates_new_version(self):
        policy = ManagedPolicy("http://opa", self.console, {})
        self.console.save_version("second", "Change")
        with patch.object(policy, "evaluate_sources", return_value=[]), patch.object(policy, "install"):
            self.assertEqual(policy.rollback(1), 3)
        self.assertEqual(self.console.active()["source"], "package toolgate.authz")
