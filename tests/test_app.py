import os
import tempfile
import unittest
from datetime import date, timedelta

from travel_app import create_app
from travel_app.db import get_db


class TravelAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".sqlite3")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def csrf_token(self):
        self.client.get("/book")
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def test_home_page_and_destination_api(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Go somewhere", response.data)

        api_response = self.client.get("/api/destinations")
        self.assertEqual(api_response.status_code, 200)
        self.assertEqual(len(api_response.get_json()), 8)

    def test_invalid_booking_is_rejected(self):
        response = self.client.post(
            "/book", data={"_csrf": self.csrf_token(), "email": "not-an-email"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Please enter your full name", response.data)

    def test_valid_booking_is_persisted(self):
        with self.app.app_context():
            destination_id = get_db().execute(
                "SELECT id FROM destinations ORDER BY id LIMIT 1"
            ).fetchone()["id"]

        response = self.client.post(
            "/book",
            data={
                "_csrf": self.csrf_token(),
                "destination_id": destination_id,
                "full_name": "Aarav Sharma",
                "email": "aarav@example.com",
                "phone": "+91 98765 43210",
                "travelers": "2",
                "departure_date": (date.today() + timedelta(days=30)).isoformat(),
                "notes": "A relaxed itinerary, please.",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/booking/1/success", response.headers["Location"])

        with self.app.app_context():
            booking = get_db().execute("SELECT * FROM bookings").fetchone()
            self.assertEqual(booking["full_name"], "Aarav Sharma")
            self.assertEqual(booking["status"], "pending")


if __name__ == "__main__":
    unittest.main()
