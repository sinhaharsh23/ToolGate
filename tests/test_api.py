import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from gateway.identity import Identity, issue_token
from gateway.main import create_app
from gateway.policy import Decision, PolicyUnavailable

KEY = "test-only-signing-key-with-more-than-32-bytes"


class GatewayApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {
            "TOOLGATE_SIGNING_KEY": KEY,
            "TOOLGATE_ADMIN_TOKEN": "test-only-admin-token-with-more-than-32-bytes",
            "TOOLGATE_DB": str(Path(self.temp.name) / "decisions.sqlite"),
            "TOOLGATE_TASKS": "config/tasks.json",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.policy = patch("gateway.main.ManagedPolicy")
        policy_class = self.policy.start()
        self.addCleanup(self.policy.stop)
        self.evaluate = policy_class.return_value.evaluate
        self.evaluate.return_value = Decision("allow", "files.finance_read", "Allowed.")
        self.tool = patch("gateway.main.http_tool")
        self.execute = self.tool.start().return_value
        self.addCleanup(self.tool.stop)
        self.execute.return_value = {"content": "Synthetic summary."}
        self.client = TestClient(create_app())
        self.addCleanup(self.client.close)
        self.token = issue_token(Identity("finance-agent", "finance-user"), KEY.encode())
        self.body = {
            "task_id": "finance-summary",
            "tool": "read_file",
            "arguments": {"path": "finance/summary.txt"},
        }

    def request(self):
        return self.client.post("/tools/call", json=self.body,
                                headers={"Authorization": f"Bearer {self.token}"})

    def test_allowed_request_reaches_tool(self):
        response = self.request()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "executed")
        self.execute.assert_called_once_with(self.body["arguments"])

    def test_denial_never_calls_tool(self):
        self.evaluate.return_value = Decision("deny", "files.private", "Access denied.")
        response = self.request()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"]["rule_id"], "files.private")
        self.execute.assert_not_called()

    def test_opa_failure_returns_service_unavailable(self):
        self.evaluate.side_effect = PolicyUnavailable("offline")
        self.assertEqual(self.request().status_code, 503)
        self.execute.assert_not_called()

    def test_missing_token_is_rejected(self):
        response = self.client.post("/tools/call", json=self.body)
        self.assertEqual(response.status_code, 401)
        self.execute.assert_not_called()

    def test_invalid_payload_is_rejected(self):
        self.body["agent_id"] = "finance-agent"
        self.assertEqual(self.request().status_code, 422)
        self.execute.assert_not_called()

    def test_other_task_is_rejected(self):
        self.body["task_id"] = "unassigned"
        self.assertEqual(self.request().status_code, 403)
        self.evaluate.assert_not_called()
        self.execute.assert_not_called()

    def test_rpc_uses_same_authorization(self):
        response = self.client.post("/rpc", headers={
            "Authorization": f"Bearer {self.token}", "X-Task-Id": "finance-summary",
        }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "read_file", "arguments": {"path": "finance/summary.txt"},
        }})
        self.assertEqual(response.json()["result"]["status"], "executed")
        self.evaluate.assert_called_once()

    def test_admin_routes_require_separate_credentials(self):
        response = self.client.get("/admin/approvals", headers={"Authorization": f"Bearer {self.token}"})
        self.assertEqual(response.status_code, 401)

    def test_strict_tool_argument_types(self):
        self.body.update(tool="send_email", arguments={
            "to": "a@cehpoint.example", "body": "Synthetic", "contains_invoice": "false",
        })
        self.assertEqual(self.request().status_code, 422)
        self.evaluate.assert_not_called()
        self.execute.assert_not_called()

    def test_unexpected_tool_argument_is_rejected(self):
        self.body["arguments"]["secret"] = "must-not-echo"
        response = self.request()
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("must-not-echo", response.text)
        self.evaluate.assert_not_called()

    def test_body_size_limit(self):
        self.body["arguments"]["path"] = "a" * (128 * 1024)
        self.assertEqual(self.request().status_code, 413)
        self.evaluate.assert_not_called()

    def test_opa_health_returns_unavailable(self):
        with patch("gateway.main.ManagedPolicy") as policy:
            policy.return_value.health.return_value = "down"
            with TestClient(create_app()) as client:
                response = client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "degraded", "opa": "down"})

    def test_invalid_admin_configuration_fails_startup(self):
        with patch.dict(os.environ, {"TOOLGATE_ADMIN_TOKEN": KEY}):
            with self.assertRaises(RuntimeError):
                create_app()

    def test_rpc_rejects_extra_parameters(self):
        response = self.client.post("/rpc", headers={
            "Authorization": f"Bearer {self.token}", "X-Task-Id": "finance-summary",
        }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "read_file", "arguments": {"path": "finance/summary.txt"}, "user": "other",
        }})
        self.assertEqual(response.json()["error"]["code"], -32602)
        self.evaluate.assert_not_called()
