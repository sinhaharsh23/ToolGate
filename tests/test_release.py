import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gateway.export_decisions import export
from gateway.mock_files import load_files
from gateway.store import DecisionStore
from gateway.tool_server import load_invoices


class ReleaseTests(unittest.TestCase):
    def test_custom_file_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "files.json"
            path.write_text(json.dumps({"finance/reviewer.txt": "New sample"}))
            with patch.dict(os.environ, {"TOOLGATE_FILES": str(path)}):
                self.assertEqual(load_files()["finance/reviewer.txt"], "New sample")

    def test_custom_invoice_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invoices.json"
            record = {"invoice_id": "INV-003", "amount": 3500,
                      "recipient": "accounts@cehpoint.example", "note": "New sample"}
            path.write_text(json.dumps({"INV-003": record}))
            with patch.dict(os.environ, {"TOOLGATE_INVOICES": str(path)}):
                self.assertEqual(load_invoices()["INV-003"], record)

    def test_export_excludes_arguments(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "audit.sqlite")
            store = DecisionStore(path)
            store.save({
                "id": "sample", "created_at": "2026-12-29T00:00:00Z",
                "agent_id": "finance-agent", "user_id": "finance-user",
                "task_id": "finance-summary", "tool": "send_email",
                "outcome": "deny", "rule_id": "email.external_recipient",
                "reason": "External recipient.", "execution_status": "not_executed",
            }, {"arguments": {"body": "Private demo body"}})
            records = export(path)
            self.assertEqual(records[0]["id"], "sample")
            self.assertNotIn("Private demo body", json.dumps(records))
            self.assertNotIn("arguments", records[0])
