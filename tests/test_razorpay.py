import hashlib
import hmac
import json
import asyncio
import gc
import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import httpx

from travel_app import create_app
from travel_app.db import close_db, get_db
from travel_app.razorpay_service import RazorpayService, booking_payment_token, payment_amount_in_subunits


class ResponseAdapter:
    def __init__(self, response):
        self._response = response

    def __getattr__(self, name):
        return getattr(self._response, name)

    def get_json(self):
        return self._response.json()


class SyncASGIClient:
    def __init__(self, app):
        self.app = app
        self.cookies = httpx.Cookies()

    def post(self, url, **kwargs):
        async def send_request():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
                cookies=self.cookies,
                follow_redirects=False,
            ) as client:
                response = await client.post(url, **kwargs)
                self.cookies.update(client.cookies)
                return response

        return ResponseAdapter(asyncio.run(send_request()))


class FakeRazorpayResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class RazorpayServiceTest(unittest.TestCase):
    def test_order_request_uses_basic_auth_and_smallest_currency_unit(self):
        service = RazorpayService(
            enabled=True,
            key_id="rzp_test_key",
            key_secret="rzp_test_secret",
            api_base_url="https://api.example.test/v1",
        )
        with patch(
            "travel_app.razorpay_service.urlopen",
            return_value=FakeRazorpayResponse({"id": "order_Roamly123", "amount": 3700000, "currency": "INR"}),
        ) as open_url:
            result = service.create_order(
                amount=3700000,
                currency="INR",
                receipt="TRV-00001-abcd1234",
                notes={"booking_reference": "TRV-00001"},
            )
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.example.test/v1/orders")
        self.assertEqual(request.get_header("Authorization"), "Basic cnpwX3Rlc3Rfa2V5OnJ6cF90ZXN0X3NlY3JldA==")
        self.assertEqual(json.loads(request.data), {
            "amount": 3700000,
            "currency": "INR",
            "receipt": "TRV-00001-abcd1234",
            "notes": {"booking_reference": "TRV-00001"},
        })
        self.assertEqual(result["id"], "order_Roamly123")

    def test_signature_and_amount_helpers(self):
        signature = hmac.new(b"secret", b"order_1|pay_1", hashlib.sha256).hexdigest()
        self.assertTrue(RazorpayService.verify_signature(
            order_id="order_1", payment_id="pay_1", signature=signature, key_secret="secret"
        ))
        self.assertFalse(RazorpayService.verify_signature(
            order_id="order_1", payment_id="pay_1", signature="bad", key_secret="secret"
        ))
        self.assertEqual(payment_amount_in_subunits(37000), 3700000)
        self.assertEqual(len(booking_payment_token("secret", 1, "traveller@example.com")), 64)
        webhook_signature = hmac.new(b"webhook", b"{}", hashlib.sha256).hexdigest()
        self.assertTrue(RazorpayService.verify_webhook_signature(
            raw_body=b"{}", signature=webhook_signature, webhook_secret="webhook"
        ))


class RazorpayPaymentFlowTest(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".sqlite3")
        self.app = create_app({
            "TESTING": True,
            "DATABASE": self.db_path,
            "SECRET_KEY": "test-secret",
            "ADMIN_TOKEN": "admin-secret",
        })
        self.client = SyncASGIClient(self.app)

    def tearDown(self):
        close_db()
        gc.collect()
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def _api_booking(self):
        return self.client.post(
            "/api/v2/bookings",
            json={
                "destination_id": 1,
                "full_name": "Aarav Sharma",
                "email": "aarav@example.com",
                "phone": "+91 98765 43210",
                "travelers": 2,
                "departure_date": (date.today() + timedelta(days=30)).isoformat(),
                "notes": "Please keep the route relaxed.",
            },
        )

    def test_payment_order_and_signature_verification_persist_status(self):
        self.app.config.update({
            "RAZORPAY_ENABLED": True,
            "RAZORPAY_KEY_ID": "rzp_test_key",
            "RAZORPAY_KEY_SECRET": "rzp_test_secret",
        })
        booking = self._api_booking()
        self.assertEqual(booking.status_code, 201)
        booking_payload = booking.get_json()
        with patch.object(
            RazorpayService,
            "create_order",
            return_value={"id": "order_Roamly123", "amount": 3700000, "currency": "INR"},
        ):
            order = self.client.post(
                "/api/v2/bookings/1/payment-order",
                json={"token": booking_payload["payment_token"]},
            )
        self.assertEqual(order.status_code, 200)
        self.assertEqual(order.get_json()["amount"], 3700000)
        signature = hmac.new(
            b"rzp_test_secret", b"order_Roamly123|pay_Roamly123", hashlib.sha256
        ).hexdigest()
        verified = self.client.post(
            "/api/v2/bookings/1/payment/verify",
            json={
                "token": booking_payload["payment_token"],
                "razorpay_order_id": "order_Roamly123",
                "razorpay_payment_id": "pay_Roamly123",
                "razorpay_signature": signature,
            },
        )
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.get_json()["status"], "paid")
        with self.app.app_context():
            payment = get_db().execute("SELECT * FROM payment_orders").fetchone()
            self.assertEqual(payment["status"], "paid")
            self.assertEqual(payment["provider_payment_id"], "pay_Roamly123")

        with patch.object(
            RazorpayService,
            "create_refund",
            return_value={"id": "rfnd_Roamly123", "status": "processed"},
        ):
            refund = self.client.post(
                "/api/v2/admin/payment-orders/1/refund",
                headers={"X-Admin-Token": "admin-secret"},
                json={"amount": 100, "reason": "Customer cancellation"},
            )
        self.assertEqual(refund.status_code, 200)
        self.assertEqual(refund.get_json()["provider_refund_id"], "rfnd_Roamly123")
        with self.app.app_context():
            payment = get_db().execute("SELECT * FROM payment_orders").fetchone()
            self.assertEqual(payment["refunded_amount"], 10000)
            self.assertEqual(payment["status"], "partially_refunded")

    def test_signed_webhook_is_idempotent_and_updates_payment(self):
        self.app.config.update({
            "RAZORPAY_ENABLED": True,
            "RAZORPAY_KEY_ID": "rzp_test_key",
            "RAZORPAY_KEY_SECRET": "rzp_test_secret",
            "RAZORPAY_WEBHOOK_ENABLED": True,
            "RAZORPAY_WEBHOOK_SECRET": "webhook-secret",
        })
        booking = self._api_booking()
        with patch.object(
            RazorpayService,
            "create_order",
            return_value={"id": "order_Webhook123", "amount": 3700000, "currency": "INR"},
        ):
            order = self.client.post(
                "/api/v2/bookings/1/payment-order",
                json={"token": booking.get_json()["payment_token"]},
            )
        self.assertEqual(order.status_code, 200)
        raw_body = json.dumps({
            "id": "evt_Webhook123",
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_Webhook123", "order_id": "order_Webhook123"}}},
        }, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(b"webhook-secret", raw_body, hashlib.sha256).hexdigest()
        headers = {"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": "evt_Webhook123"}
        processed = self.client.post("/api/v2/payments/razorpay/webhook", content=raw_body, headers=headers)
        duplicate = self.client.post("/api/v2/payments/razorpay/webhook", content=raw_body, headers=headers)
        self.assertEqual(processed.status_code, 200)
        self.assertEqual(processed.get_json()["status"], "processed")
        self.assertEqual(duplicate.get_json()["status"], "duplicate")
        with self.app.app_context():
            payment = get_db().execute("SELECT * FROM payment_orders").fetchone()
            events = get_db().execute("SELECT COUNT(*) AS count FROM payment_webhook_events").fetchone()["count"]
            self.assertEqual(payment["status"], "paid")
            self.assertEqual(payment["provider_payment_id"], "pay_Webhook123")
            self.assertEqual(events, 1)

