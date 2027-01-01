"""Small Razorpay API client and payment-token helpers.

The application uses Razorpay's HTTP API directly instead of the optional SDK so
the integration stays compatible with the project's supported Python versions.
"""

import base64
import hashlib
import hmac
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class RazorpayError(Exception):
    """Raised when Razorpay cannot create or return an order."""


class RazorpayConfigurationError(RazorpayError):
    """Raised when payments are enabled without the required credentials."""


class RazorpayService:
    def __init__(
        self,
        *,
        enabled=False,
        key_id="",
        key_secret="",
        api_base_url="https://api.razorpay.com/v1",
        timeout=10.0,
    ):
        self.enabled = bool(enabled)
        self.key_id = str(key_id or "").strip()
        self.key_secret = str(key_secret or "")
        self.api_base_url = str(api_base_url or "").rstrip("/")
        self.timeout = float(timeout)

    @classmethod
    def from_config(cls, config):
        return cls(
            enabled=config.get("RAZORPAY_ENABLED", False),
            key_id=config.get("RAZORPAY_KEY_ID", ""),
            key_secret=config.get("RAZORPAY_KEY_SECRET", ""),
            api_base_url=config.get("RAZORPAY_API_BASE_URL", "https://api.razorpay.com/v1"),
            timeout=config.get("RAZORPAY_TIMEOUT_SECONDS", 10.0),
        )

    @property
    def configured(self):
        return bool(self.enabled and self.key_id and self.key_secret and self.api_base_url)

    def _ensure_configured(self):
        if not self.configured:
            raise RazorpayConfigurationError("Razorpay is not configured")

    def create_order(self, *, amount, currency, receipt, notes=None):
        """Create a Razorpay order; ``amount`` is already in the smallest unit."""

        self._ensure_configured()
        payload = {
            "amount": int(amount),
            "currency": str(currency).upper(),
            "receipt": str(receipt),
        }
        if notes:
            payload["notes"] = {str(key): str(value) for key, value in notes.items()}
        credentials = base64.b64encode(f"{self.key_id}:{self.key_secret}".encode("utf-8")).decode("ascii")
        request = Request(
            f"{self.api_base_url}/orders",
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            raise RazorpayError(f"Razorpay order creation failed with HTTP {exc.code}") from exc
        except (OSError, URLError) as exc:
            raise RazorpayError("Razorpay order creation failed because the provider was unreachable") from exc
        try:
            result = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RazorpayError("Razorpay returned an invalid order response") from exc
        if not isinstance(result, dict) or not result.get("id"):
            raise RazorpayError("Razorpay returned an incomplete order response")
        return result

    def create_refund(self, *, payment_id, amount=None, speed="normal", receipt=None, notes=None, request_id=None):
        """Create a Razorpay refund; ``amount`` is in the smallest currency unit."""

        self._ensure_configured()
        payload = {"speed": speed}
        if amount is not None:
            payload["amount"] = int(amount)
        if receipt:
            payload["receipt"] = str(receipt)
        if notes:
            payload["notes"] = {str(key): str(value) for key, value in notes.items()}
        credentials = base64.b64encode(f"{self.key_id}:{self.key_secret}".encode("utf-8")).decode("ascii")
        headers = {
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if request_id:
            headers["X-Razorpay-Request-Id"] = str(request_id)
        request = Request(
            f"{self.api_base_url}/payments/{payment_id}/refund",
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            raise RazorpayError(f"Razorpay refund failed with HTTP {exc.code}") from exc
        except (OSError, URLError) as exc:
            raise RazorpayError("Razorpay refund failed because the provider was unreachable") from exc
        try:
            result = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RazorpayError("Razorpay returned an invalid refund response") from exc
        if not isinstance(result, dict) or not result.get("id"):
            raise RazorpayError("Razorpay returned an incomplete refund response")
        return result

    @staticmethod
    def verify_signature(*, order_id, payment_id, signature, key_secret):
        message = f"{order_id}|{payment_id}".encode("utf-8")
        expected = hmac.new(str(key_secret).encode("utf-8"), message, hashlib.sha256).hexdigest()
        return bool(signature) and hmac.compare_digest(expected, str(signature))

    @staticmethod
    def verify_webhook_signature(*, raw_body, signature, webhook_secret):
        expected = hmac.new(
            str(webhook_secret).encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        return bool(signature) and hmac.compare_digest(expected, str(signature))


def booking_payment_token(secret_key, booking_id, email):
    """Return a stable, unguessable token for the booking payment actions."""

    value = f"pay:{booking_id}:{email}".encode("utf-8")
    return hmac.new(str(secret_key).encode("utf-8"), value, hashlib.sha256).hexdigest()


def payment_amount_in_subunits(amount):
    """Convert an INR rupee amount to Razorpay paise without float rounding."""

    return int(amount) * 100
