import unittest
from unittest.mock import patch

from travel_app.email_service import EmailService


class FakeSMTP:
    messages = []

    def __init__(self, host, port, timeout):
        self.host = host
        self.port = port
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def ehlo(self):
        return None

    def starttls(self, context):
        return None

    def login(self, username, password):
        return None

    def send_message(self, message):
        self.messages.append(message)


class EmailServiceTestCase(unittest.TestCase):
    def setUp(self):
        FakeSMTP.messages = []

    @patch("travel_app.email_service.smtplib.SMTP", FakeSMTP)
    def test_booking_notifications_send_confirmation_and_admin_message(self):
        service = EmailService(
            enabled=True,
            host="smtp.example.com",
            username="user",
            password="secret",
            from_address="travel@example.com",
            admin_address="admin@example.com",
        )
        booking = {
            "id": 12,
            "full_name": "Aarav Sharma",
            "email": "aarav@example.com",
            "phone": "+91 98765 43210",
            "destination_name": "Snow Valley, Kashmir",
            "departure_date": "2027-02-01",
            "travelers": 2,
            "quoted_amount": 37000,
            "notes": "A relaxed itinerary, please.",
        }
        self.assertTrue(service.send_booking_confirmation(booking))
        self.assertTrue(service.send_booking_admin_notification(booking))
        self.assertEqual(len(FakeSMTP.messages), 2)
        self.assertEqual(FakeSMTP.messages[0]["To"], "aarav@example.com")
        self.assertIn("TRV-00012", FakeSMTP.messages[0]["Subject"])
        self.assertEqual(FakeSMTP.messages[1]["To"], "admin@example.com")

    @patch("travel_app.email_service.smtplib.SMTP")
    def test_disabled_email_does_not_connect(self, smtp):
        service = EmailService(enabled=False)
        self.assertFalse(service.send(recipient="user@example.com", subject="Test", body="Test"))
        smtp.assert_not_called()

    @patch("travel_app.email_service.smtplib.SMTP", FakeSMTP)
    def test_booking_status_update_notifies_traveller(self):
        service = EmailService(
            enabled=True,
            host="smtp.example.com",
            from_address="travel@example.com",
            admin_address="admin@example.com",
        )
        booking = {
            "id": 12,
            "full_name": "Aarav Sharma",
            "email": "aarav@example.com",
            "destination_name": "Snow Valley, Kashmir",
            "status": "confirmed",
        }
        self.assertTrue(service.send_booking_status_update(booking, "pending"))
        self.assertEqual(len(FakeSMTP.messages), 1)
        self.assertEqual(FakeSMTP.messages[0]["To"], "aarav@example.com")
        self.assertIn("confirmed", FakeSMTP.messages[0].get_content())


if __name__ == "__main__":
    unittest.main()
