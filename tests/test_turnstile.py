import json
import unittest
from unittest.mock import patch

from travel_app.turnstile_service import allow_public_form


class FakeTurnstileResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class TurnstileTestCase(unittest.TestCase):
    def test_server_side_verification_sends_secret_and_token(self):
        config = {
            "TURNSTILE_ENABLED": True,
            "TURNSTILE_SECRET_KEY": "secret-value",
            "TURNSTILE_VERIFY_URL": "https://turnstile.test/siteverify",
            "TURNSTILE_TIMEOUT_SECONDS": 3,
        }
        with patch("travel_app.turnstile_service.urlopen", return_value=FakeTurnstileResponse({"success": True})) as mocked:
            self.assertTrue(allow_public_form(config, "", "token-value", "203.0.113.10"))
        request = mocked.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["secret"], "secret-value")
        self.assertEqual(body["response"], "token-value")
        self.assertEqual(body["remoteip"], "203.0.113.10")

    def test_honeypot_rejects_without_calling_provider(self):
        config = {"TURNSTILE_ENABLED": True, "TURNSTILE_SECRET_KEY": "secret-value"}
        with patch("travel_app.turnstile_service.urlopen") as mocked:
            self.assertFalse(allow_public_form(config, "filled-by-bot", "", ""))
        mocked.assert_not_called()
