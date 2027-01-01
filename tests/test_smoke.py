import unittest

from scripts.smoke import validate_health, validate_metadata, validate_security_headers


class SmokeChecksTestCase(unittest.TestCase):
    def test_health_and_metadata_validators_accept_launch_payloads(self):
        validate_health({"status": "ok", "database": "ok", "environment": "production"}, expect_production=True)
        validate_metadata({"api_version": "v2", "name": "Roamly API"})

    def test_security_validator_requires_hsts_for_https_launch(self):
        with self.assertRaises(SystemExit):
            validate_security_headers(
                {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'self'", "X-Request-ID": "abc"},
                require_hsts=True,
            )
        validate_security_headers(
            {
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'",
                "X-Request-ID": "abc",
                "Strict-Transport-Security": "max-age=31536000",
            },
            require_hsts=True,
        )
