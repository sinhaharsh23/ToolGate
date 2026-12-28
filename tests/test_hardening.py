import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from gateway.identity import Identity, InvalidIdentity, issue_token, verify_token
from gateway.validation import validate_arguments
from scripts.setup_env import setup


class SetupTests(unittest.TestCase):
    def test_setup_creates_two_secrets_and_preserves_them(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            self.assertTrue(setup(path))
            initial = path.read_text()
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            values = [line.split("=", 1)[1] for line in initial.splitlines()]
            self.assertEqual(len(values), 2)
            self.assertNotEqual(*values)
            self.assertFalse(setup(path))
            self.assertEqual(path.read_text(), initial)

    def test_invalid_existing_configuration_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("TOOLGATE_SIGNING_KEY=short\n")
            with self.assertRaises(ValueError):
                setup(path)
            self.assertEqual(path.read_text(), "TOOLGATE_SIGNING_KEY=short\n")


class CredentialTests(unittest.TestCase):
    def test_expired_token_is_rejected(self):
        key = b"x" * 32
        with patch("gateway.identity.time.time", return_value=100):
            token = issue_token(Identity("agent", "user"), key, ttl=10)
        with patch("gateway.identity.time.time", return_value=111):
            with self.assertRaises(InvalidIdentity):
                verify_token(token, key)

    def test_excessive_lifetime_is_rejected(self):
        with self.assertRaises(ValueError):
            issue_token(Identity("agent", "user"), b"x" * 32, ttl=3601)

    def test_bad_identity_is_rejected_by_issuer(self):
        with self.assertRaises(ValueError):
            issue_token(Identity("agent\n", "user"), b"x" * 32)


class ArgumentTests(unittest.TestCase):
    def test_amount_must_be_finite_positive_number(self):
        for amount in (True, "100", float("inf"), float("nan"), 0, -1, 10**1000):
            with self.subTest(amount=type(amount).__name__):
                with self.assertRaises(ValidationError):
                    validate_arguments("issue_invoice", {"recipient": "a@cehpoint.example",
                                                         "amount": amount})

    def test_multiple_recipients_are_invalid(self):
        with self.assertRaises(ValidationError):
            validate_arguments("send_email", {"to": "a@cehpoint.example,b@outside.net",
                                             "body": "Synthetic", "contains_invoice": False})
