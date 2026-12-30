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
                "ADMIN_TOKEN": "admin-secret",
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

    def booking_payload(self, email="aarav@example.com"):
        with self.app.app_context():
            destination_id = get_db().execute(
                "SELECT id FROM destinations ORDER BY id LIMIT 1"
            ).fetchone()["id"]
        return {
            "_csrf": self.csrf_token(),
            "destination_id": destination_id,
            "full_name": "Aarav Sharma",
            "email": email,
            "phone": "+91 98765 43210",
            "travelers": "2",
            "departure_date": (date.today() + timedelta(days=30)).isoformat(),
            "notes": "A relaxed itinerary, please.",
        }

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
        response = self.client.post(
            "/book",
            data=self.booking_payload(),
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/booking/1/success", response.headers["Location"])

        with self.app.app_context():
            booking = get_db().execute("SELECT * FROM bookings").fetchone()
            self.assertEqual(booking["full_name"], "Aarav Sharma")
            self.assertEqual(booking["status"], "pending")
            self.assertEqual(booking["quoted_amount"], 37000)

    def test_versioned_api_and_openapi_document(self):
        versioned = self.client.get("/api/v1/destinations")
        detail = self.client.get("/api/v1/destinations/kashmir")
        openapi = self.client.get("/api/openapi.json")
        self.assertEqual(versioned.status_code, 200)
        self.assertEqual(len(versioned.get_json()), 8)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.get_json()["slug"], "kashmir")
        self.assertEqual(openapi.status_code, 200)
        self.assertEqual(openapi.get_json()["openapi"], "3.0.3")

    def test_contact_newsletter_and_review_workflows(self):
        token = self.csrf_token()
        contact = self.client.post(
            "/contact",
            data={
                "_csrf": token,
                "full_name": "Aarav Sharma",
                "email": "aarav@example.com",
                "subject": "A question",
                "message": "Could you suggest a slower route through the mountains?",
            },
        )
        subscribe = self.client.post(
            "/subscribe", data={"_csrf": token, "email": "aarav@example.com"}
        )
        review = self.client.post(
            "/destinations/kashmir/reviews",
            data={
                "_csrf": token,
                "full_name": "Aarav Sharma",
                "rating": "5",
                "comment": "A beautiful place to slow down and notice the details.",
            },
        )
        self.assertEqual(contact.status_code, 302)
        self.assertEqual(subscribe.status_code, 302)
        self.assertEqual(review.status_code, 302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) AS count FROM contact_messages").fetchone()["count"], 1)
            self.assertEqual(get_db().execute("SELECT COUNT(*) AS count FROM newsletter_subscribers").fetchone()["count"], 1)
            self.assertEqual(get_db().execute("SELECT rating FROM destination_reviews").fetchone()["rating"], 5)

    def test_admin_status_and_csv_export(self):
        self.client.post("/book", data=self.booking_payload())
        with self.app.app_context():
            booking_id = get_db().execute("SELECT id FROM bookings").fetchone()["id"]
        updated = self.client.post(
            f"/api/admin/bookings/{booking_id}/status",
            headers={"X-Admin-Token": "admin-secret"},
            json={"status": "confirmed"},
        )
        exported = self.client.get(
            "/admin/bookings.csv", headers={"X-Admin-Token": "admin-secret"}
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["status"], "confirmed")
        self.assertEqual(exported.status_code, 200)
        self.assertIn(b"reference,full_name", exported.data)

    def test_api_filters_and_paginates(self):
        response = self.client.get("/api/destinations?q=Kashmir&limit=1&page=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()), 1)
        self.assertEqual(response.headers["X-Total-Count"], "1")
        self.assertEqual(response.headers["X-Page"], "1")

    def test_csrf_token_is_required(self):
        response = self.client.post("/book", data={"email": "not-an-email"})
        self.assertEqual(response.status_code, 400)

    def test_duplicate_booking_is_rejected(self):
        payload = self.booking_payload()
        first = self.client.post("/book", data=payload)
        second = self.client.post("/book", data=payload)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 409)
        self.assertIn(b"similar pending request", second.data)

    def test_health_and_security_headers(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["database"], "ok")
        self.assertTrue(response.headers["X-Request-ID"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_admin_dashboard_requires_token(self):
        denied = self.client.get("/admin/bookings")
        allowed = self.client.get(
            "/admin/bookings", headers={"X-Admin-Token": "admin-secret"}
        )
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(allowed.status_code, 200)

    def test_api_contract_headers_and_errors(self):
        response = self.client.get("/api/v1/destinations?limit=0")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.headers["X-API-Version"], "v1")
        self.assertEqual(response.get_json()["error"], "limit must be between 1 and 50")

    def test_api_cache_and_admin_message_lifecycle(self):
        first = self.client.get("/api/v1/destinations")
        second = self.client.get("/api/v1/destinations", headers={"If-None-Match": first.headers["ETag"]})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 304)
        self.assertIn("max-age=60", first.headers["Cache-Control"])

        subscriber = self.client.post("/subscribe", data={"_csrf": self.csrf_token(), "email": "leave@example.com"})
        self.assertEqual(subscriber.status_code, 302)
        unsubscribed = self.client.post("/api/v1/newsletter/unsubscribe", json={"email": "leave@example.com"})
        self.assertEqual(unsubscribed.get_json()["status"], "unsubscribed")

        self.client.post("/api/v1/contact", json={"full_name": "Aarav Sharma", "email": "aarav@example.com", "message": "Please help us choose a slower mountain route."})
        with self.app.app_context():
            message_id = get_db().execute("SELECT id FROM contact_messages").fetchone()["id"]
        marked = self.client.post(f"/api/admin/contact/{message_id}/read", headers={"X-Admin-Token": "admin-secret"})
        self.assertEqual(marked.status_code, 200)

    def test_contact_json_api(self):
        response = self.client.post(
            "/api/v1/contact",
            json={
                "full_name": "Aarav Sharma",
                "email": "aarav@example.com",
                "message": "Please suggest a calm route through the mountains.",
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["status"], "received")

    def test_idempotent_booking_reuses_existing_request(self):
        payload = self.booking_payload(email="idempotent@example.com")
        first = self.client.post("/book", data=payload, headers={"Idempotency-Key": "trip-123"})
        second = self.client.post("/book", data=payload, headers={"Idempotency-Key": "trip-123"})
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(first.headers["Location"], second.headers["Location"])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) AS count FROM bookings").fetchone()["count"], 1)

    def test_reviews_api_and_admin_analytics(self):
        self.client.post(
            "/destinations/kashmir/reviews",
            data={"_csrf": self.csrf_token(), "full_name": "Aarav Sharma", "rating": "5", "comment": "A thoughtful and beautiful escape."},
        )
        reviews = self.client.get("/api/v1/destinations/kashmir/reviews")
        analytics = self.client.get("/api/admin/analytics", headers={"X-Admin-Token": "admin-secret"})
        self.assertEqual(reviews.status_code, 200)
        self.assertEqual(reviews.get_json()[0]["rating"], 5)
        self.assertEqual(analytics.status_code, 200)
        self.assertEqual(analytics.get_json()["approved_reviews"], 1)

    def test_review_reactions_and_cancellation_api(self):
        self.client.post(
            "/destinations/kashmir/reviews",
            data={"_csrf": self.csrf_token(), "full_name": "Aarav Sharma", "rating": "5", "comment": "A thoughtful and beautiful escape."},
        )
        with self.app.app_context():
            review_id = get_db().execute("SELECT id FROM destination_reviews").fetchone()["id"]
        helpful = self.client.post(f"/api/v1/reviews/{review_id}/helpful")
        repeat_helpful = self.client.post(f"/api/v1/reviews/{review_id}/helpful")
        report = self.client.post(f"/api/v1/reviews/{review_id}/report", json={"reason": "This needs a closer look."})
        self.assertEqual(helpful.status_code, 200)
        self.assertEqual(repeat_helpful.get_json()["helpful_count"], 1)
        self.assertEqual(report.status_code, 201)

        self.client.post("/book", data=self.booking_payload(email="cancel@example.com"))
        with self.app.app_context():
            booking_id = get_db().execute("SELECT id FROM bookings").fetchone()["id"]
        cancellation = self.client.post(
            f"/api/v1/bookings/{booking_id}/cancellation",
            json={"email": "cancel@example.com", "reason": "Plans have changed."},
        )
        duplicate = self.client.post(
            f"/api/v1/bookings/{booking_id}/cancellation",
            json={"email": "cancel@example.com", "reason": "Plans have changed again."},
        )
        self.assertEqual(cancellation.status_code, 201)
        self.assertEqual(duplicate.status_code, 409)

    def test_database_cli_commands(self):
        runner = self.app.test_cli_runner()
        seed_result = runner.invoke(args=["seed-db"])
        self.assertEqual(seed_result.exit_code, 0)
        output_fd, output_path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(output_fd)
        os.unlink(output_path)
        backup_result = runner.invoke(args=["backup-db", "--output", output_path])
        self.assertEqual(backup_result.exit_code, 0)
        self.assertTrue(os.path.exists(output_path))
        os.unlink(output_path)


if __name__ == "__main__":
    unittest.main()
