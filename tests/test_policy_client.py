import io
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from gateway.policy import OpaClient, PolicyUnavailable


class OpaClientTests(unittest.TestCase):
    def setUp(self):
        self.client = OpaClient("http://opa:8181")

    @patch("gateway.policy.urlopen")
    def test_reads_structured_decision(self, open_url):
        response = {"result": {
            "outcome": "allow",
            "rule_id": "files.finance_read",
            "reason": "Approved.",
        }}
        open_url.return_value = io.BytesIO(json.dumps(response).encode())
        decision = self.client.evaluate({"tool": "read_file"})
        self.assertEqual(decision.outcome, "allow")
        request = open_url.call_args.args[0]
        self.assertEqual(json.loads(request.data), {"input": {"tool": "read_file"}})
        self.assertTrue(request.full_url.endswith("/v1/data/toolgate/authz/decision"))

    @patch("gateway.policy.urlopen")
    def test_missing_decision_fails_closed(self, open_url):
        open_url.return_value = io.BytesIO(b"{}")
        with self.assertRaises(PolicyUnavailable):
            self.client.evaluate({})

    @patch("gateway.policy.urlopen")
    def test_unknown_outcome_fails_closed(self, open_url):
        open_url.return_value = io.BytesIO(
            b'{"result":{"outcome":"unknown","rule_id":"x","reason":"x"}}'
        )
        with self.assertRaises(PolicyUnavailable):
            self.client.evaluate({})

    @patch("gateway.policy.urlopen", side_effect=URLError("offline"))
    def test_unreachable_opa_fails_closed(self, open_url):
        with self.assertRaises(PolicyUnavailable):
            self.client.evaluate({})
