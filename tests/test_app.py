import asyncio
import gc
import os
import re
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import httpx

from travel_app import create_app
from travel_app.db import close_db, get_db


class ResponseAdapter:
    def __init__(self, response):
        self._response = response

    def __getattr__(self, name):
        return getattr(self._response, name)

    @property
    def data(self):
        return self._response.content

    def get_json(self):
        return self._response.json()


class SyncASGIClient:
    def __init__(self, app):
        self.app = app
        self.cookies = httpx.Cookies()

    def request(self, method, url, **kwargs):
        async def send_request():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
                cookies=self.cookies,
                follow_redirects=False,
            ) as client:
                response = await client.request(method, url, **kwargs)
                self.cookies.update(client.cookies)
                return response

        return ResponseAdapter(asyncio.run(send_request()))

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def put(self, url, **kwargs):
        return self.request("PUT", url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request("DELETE", url, **kwargs)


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
        self.client = SyncASGIClient(self.app)

    def tearDown(self):
        close_db()
        gc.collect()
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def csrf_token(self):
        response = self.client.get("/book")
        return re.search(r'name="_csrf" value="([^"]+)"', response.text).group(1)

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

    def test_legal_policy_pages_are_public_and_linked(self):
        home = self.client.get("/")
        privacy = self.client.get("/privacy")
        terms = self.client.get("/terms")
        cancellation = self.client.get("/cancellation-policy")
        self.assertEqual(privacy.status_code, 200)
        self.assertEqual(terms.status_code, 200)
        self.assertEqual(cancellation.status_code, 200)
        self.assertIn(b"Privacy policy", home.data)
        self.assertIn(b"Terms", home.data)
        self.assertIn(b"Cancellation policy", home.data)

    def test_contact_email_is_configurable(self):
        self.app.config["CONTACT_EMAIL"] = "hello@roamly.test"
        response = self.client.get("/contact")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"mailto:hello@roamly.test", response.data)
        self.assertIn(b"hello@roamly.test", response.data)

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
        native_openapi = self.client.get("/openapi.json")
        docs = self.client.get("/docs")
        self.assertEqual(versioned.status_code, 200)
        self.assertEqual(len(versioned.get_json()), 8)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.get_json()["slug"], "kashmir")
        self.assertEqual(openapi.status_code, 200)
        self.assertEqual(openapi.get_json()["openapi"], "3.0.3")
        self.assertEqual(native_openapi.status_code, 200)
        self.assertIn("/api/v1/destinations/{slug}", native_openapi.get_json()["paths"])
        self.assertEqual(docs.status_code, 200)

    def test_native_fastapi_v2_contracts(self):
        destinations = self.client.get("/api/v2/destinations?limit=2")
        detail = self.client.get("/api/v2/destinations/kashmir")
        search = self.client.get("/api/v2/destination-search?q=valley")
        rules = self.client.get("/api/v2/booking-rules")
        metadata = self.client.get("/api/v2/meta")
        live = self.client.get("/health/live")
        ready = self.client.get("/health/ready")
        invalid_contact = self.client.post("/api/v2/contact", json={"full_name": "A", "email": "bad", "message": "short"})
        contact = self.client.post(
            "/api/v2/contact",
            json={"full_name": "Aarav Sharma", "email": "aarav@example.com", "message": "Please suggest a calm route through the mountains."},
        )
        denied_admin = self.client.get("/api/v2/admin/bookings/1")
        self.assertEqual(destinations.status_code, 200)
        self.assertEqual(len(destinations.get_json()["items"]), 2)
        self.assertEqual(destinations.headers["X-Total-Count"], "8")
        self.assertEqual(destinations.headers["X-Page"], "1")
        self.assertEqual(destinations.headers["X-Per-Page"], "2")
        self.assertEqual(detail.get_json()["slug"], "kashmir")
        self.assertEqual(search.status_code, 200)
        self.assertGreaterEqual(len(search.get_json()["local"]), 1)
        self.assertFalse(search.get_json()["external_configured"])
        self.assertEqual(rules.get_json()["currency"], "INR")
        self.assertEqual(metadata.get_json()["api_version"], "v2")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(ready.get_json()["database"], "ok")
        self.assertEqual(invalid_contact.status_code, 422)
        self.assertEqual(contact.status_code, 201)
        self.assertEqual(denied_admin.status_code, 401)
        self.assertTrue(float(metadata.headers["X-Process-Time-Ms"]) >= 0)
        self.assertEqual(metadata.headers["X-RateLimit-Limit"], "120")

    def test_native_catalogue_and_booking_extensions(self):
        categories = self.client.get("/api/v2/destination-categories")
        filtered = self.client.get("/api/v2/destinations?min_price=18000&max_price=23000&sort=price_asc")
        quote = self.client.get("/api/v2/booking-quote?destination_id=1&travelers=3")
        detail = self.client.get("/api/v2/destinations/kashmir")
        cached_detail = self.client.get(
            "/api/v2/destinations/kashmir",
            headers={"If-None-Match": detail.headers["ETag"]},
        )
        booking_payload = {
            "destination_id": 1,
            "full_name": "Aarav Sharma",
            "email": "native@example.com",
            "phone": "+91 98765 43210",
            "travelers": 3,
            "departure_date": (date.today() + timedelta(days=30)).isoformat(),
            "notes": "Please keep the route relaxed.",
        }
        created = self.client.post(
            "/api/v2/bookings",
            headers={"Idempotency-Key": "native-trip-1"},
            json=booking_payload,
        )
        repeated = self.client.post(
            "/api/v2/bookings",
            headers={"Idempotency-Key": "native-trip-1"},
            json=booking_payload,
        )
        self.assertEqual(categories.status_code, 200)
        self.assertIn("Mountains", categories.get_json()["items"])
        self.assertEqual(filtered.status_code, 200)
        self.assertTrue(all(18000 <= item["price"] <= 23000 for item in filtered.get_json()["items"]))
        self.assertEqual(quote.get_json()["total"], 55500)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(cached_detail.status_code, 304)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(created.get_json()["id"], repeated.get_json()["id"])

    def test_destination_filter_metadata_and_stats(self):
        filters = self.client.get("/api/v2/destination-filters")
        stats = self.client.get("/api/v2/destination-stats")
        self.assertEqual(filters.status_code, 200)
        self.assertIn("Mountains", filters.get_json()["categories"])
        self.assertLessEqual(filters.get_json()["min_price"], filters.get_json()["max_price"])
        self.assertEqual(stats.status_code, 200)
        self.assertEqual(stats.get_json()["total"], 8)
        self.assertGreater(stats.get_json()["categories"]["Nature"], 0)

    def test_saved_trips_are_scoped_to_the_browser_session(self):
        empty = self.client.get("/api/v2/saved-trips")
        saved = self.client.post("/api/v2/saved-trips/1")
        repeated = self.client.post("/api/v2/saved-trips/1")
        listed = self.client.get("/api/v2/saved-trips")
        removed = self.client.delete("/api/v2/saved-trips/1")
        final = self.client.get("/api/v2/saved-trips")
        self.assertEqual(empty.get_json()["total"], 0)
        self.assertEqual(saved.status_code, 201)
        self.assertTrue(saved.get_json()["saved"])
        self.assertEqual(repeated.status_code, 201)
        self.assertEqual(listed.get_json()["total"], 1)
        self.assertEqual(listed.get_json()["items"][0]["slug"], "kashmir")
        self.assertFalse(removed.get_json()["saved"])
        self.assertEqual(final.get_json()["total"], 0)

    def test_destination_recommendations_return_similar_options(self):
        response = self.client.get("/api/v2/destination-recommendations?slug=kashmir&limit=3")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["destination"], "Snow Valley, Kashmir")
        self.assertLessEqual(len(response.get_json()["items"]), 3)
        self.assertNotIn("kashmir", [item["slug"] for item in response.get_json()["items"]])

    def test_booking_lookup_requires_reference_and_matching_email(self):
        payload = {
            "destination_id": 1,
            "full_name": "Aarav Sharma",
            "email": "lookup@example.com",
            "phone": "+91 98765 43210",
            "travelers": 2,
            "departure_date": (date.today() + timedelta(days=30)).isoformat(),
            "notes": "Please keep the route relaxed.",
        }
        created = self.client.post("/api/v2/bookings", json=payload)
        booking_id = created.get_json()["id"]
        found = self.client.post("/api/v2/booking-lookup", json={"reference": f"TRV-{booking_id:05d}", "email": payload["email"]})
        denied = self.client.post("/api/v2/booking-lookup", json={"reference": f"TRV-{booking_id:05d}", "email": "wrong@example.com"})
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.get_json()["destination"], "Snow Valley, Kashmir")
        self.assertEqual(denied.status_code, 404)

    def test_contact_api_is_idempotent_with_a_request_key(self):
        payload = {"full_name": "Aarav Sharma", "email": "contact-key@example.com", "message": "Please suggest a calm route through the mountains."}
        first = self.client.post("/api/v2/contact", headers={"Idempotency-Key": "contact-1"}, json=payload)
        second = self.client.post("/api/v2/contact", headers={"Idempotency-Key": "contact-1"}, json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.get_json()["id"], second.get_json()["id"])

    def test_admin_audit_csv_export_is_protected(self):
        denied = self.client.get("/api/v2/admin/audit.csv")
        allowed = self.client.get("/api/v2/admin/audit.csv", headers={"X-Admin-Token": "admin-secret"})
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("action", allowed.text.splitlines()[0])

    def test_native_community_and_admin_actions(self):
        subscribed = self.client.post("/api/v2/newsletter/subscribe", json={"email": "native-notes@example.com"})
        repeated_subscription = self.client.post("/api/v2/newsletter/subscribe", json={"email": "native-notes@example.com"})
        unsubscribed = self.client.post("/api/v2/newsletter/unsubscribe", json={"email": "native-notes@example.com"})
        resubscribed = self.client.post("/api/v2/newsletter/subscribe", json={"email": "native-notes@example.com"})
        review = self.client.post(
            "/api/v2/destinations/kashmir/reviews",
            json={"full_name": "Aarav Sharma", "rating": 5, "comment": "A calm and memorable mountain escape."},
        )
        review_id = review.get_json()["id"]
        reviews = self.client.get("/api/v2/destinations/kashmir/reviews?limit=1")
        helpful = self.client.post(f"/api/v2/reviews/{review_id}/helpful")
        repeated_helpful = self.client.post(f"/api/v2/reviews/{review_id}/helpful")
        report = self.client.post(f"/api/v2/reviews/{review_id}/report", json={"reason": "Please check this note."})
        repeated_report = self.client.post(f"/api/v2/reviews/{review_id}/report", json={"reason": "Please check this note."})
        reports = self.client.get(
            "/api/v2/admin/review-reports?status=open",
            headers={"X-Admin-Token": "admin-secret"},
        )
        report_id = reports.get_json()["items"][0]["id"]
        resolved_report = self.client.post(
            f"/api/v2/admin/review-reports/{report_id}/status",
            headers={"X-Admin-Token": "admin-secret"},
            json={"status": "resolved"},
        )
        moderated = self.client.post(
            f"/api/v2/admin/reviews/{review_id}/moderate",
            headers={"X-Admin-Token": "admin-secret"},
            json={"approved": False},
        )
        booking = self.client.post(
            "/api/v2/bookings",
            json={
                "destination_id": 1,
                "full_name": "Neha Kapoor",
                "email": "native-admin@example.com",
                "phone": "+91 98765 12345",
                "travelers": 2,
                "departure_date": (date.today() + timedelta(days=45)).isoformat(),
            },
        )
        booking_id = booking.get_json()["id"]
        cancellation = self.client.post(
            f"/api/v2/bookings/{booking_id}/cancellation",
            json={"email": "native-admin@example.com", "reason": "Plans changed slightly."},
        )
        cancellation_id = cancellation.get_json()["id"]
        cancellations = self.client.get(
            "/api/v2/admin/cancellations?status=requested",
            headers={"X-Admin-Token": "admin-secret"},
        )
        cancellation_status = self.client.post(
            f"/api/v2/admin/cancellations/{cancellation_id}/status",
            headers={"X-Admin-Token": "admin-secret"},
            json={"status": "approved"},
        )
        subscribers = self.client.get(
            "/api/v2/admin/newsletter-subscribers?active=1",
            headers={"X-Admin-Token": "admin-secret"},
        )
        admin_reviews = self.client.get(
            "/api/v2/admin/reviews?approved=0",
            headers={"X-Admin-Token": "admin-secret"},
        )
        cache_prune = self.client.post(
            "/api/v2/admin/provider-cache/prune?max_age_seconds=60",
            headers={"X-Admin-Token": "admin-secret"},
        )
        with patch("travel_app.api_v2.notify_booking_status_changed") as status_notify:
            status = self.client.post(
                f"/api/v2/admin/bookings/{booking_id}/status",
                headers={"X-Admin-Token": "admin-secret"},
                json={"status": "confirmed"},
            )
        contact = self.client.post(
            "/api/v2/contact",
            json={"full_name": "Neha Kapoor", "email": "native-contact@example.com", "message": "Could you suggest a quiet route for our trip?"},
        )
        message_id = contact.get_json()["id"]
        marked_read = self.client.post(
            f"/api/v2/admin/contact-messages/{message_id}/read",
            headers={"X-Admin-Token": "admin-secret"},
        )
        self.assertEqual(subscribed.get_json()["status"], "subscribed")
        self.assertEqual(repeated_subscription.get_json()["status"], "already_subscribed")
        self.assertEqual(unsubscribed.get_json()["status"], "unsubscribed")
        self.assertEqual(resubscribed.get_json()["status"], "subscribed")
        self.assertEqual(review.status_code, 201)
        self.assertEqual(reviews.get_json()["items"][0]["id"], review_id)
        self.assertEqual(helpful.get_json()["helpful_count"], 1)
        self.assertEqual(repeated_helpful.get_json()["helpful_count"], 1)
        self.assertTrue(report.get_json()["created"])
        self.assertFalse(repeated_report.get_json()["created"])
        self.assertEqual(reports.status_code, 200)
        self.assertEqual(reports.get_json()["total"], 1)
        self.assertEqual(reports.get_json()["items"][0]["review_id"], review_id)
        self.assertEqual(resolved_report.get_json()["status"], "resolved")
        self.assertEqual(moderated.status_code, 200)
        self.assertFalse(moderated.get_json()["approved"])
        self.assertEqual(booking.status_code, 201)
        self.assertEqual(cancellation.status_code, 201)
        self.assertEqual(cancellations.get_json()["total"], 1)
        self.assertEqual(cancellation_status.get_json()["status"], "approved")
        self.assertGreaterEqual(subscribers.get_json()["total"], 1)
        self.assertEqual(admin_reviews.get_json()["total"], 1)
        self.assertEqual(cache_prune.status_code, 200)
        self.assertEqual(status.get_json()["status"], "confirmed")
        status_notify.assert_called_once()
        self.assertEqual(marked_read.get_json()["status"], "read")

    def test_provider_fallback_endpoints_are_safe_without_keys(self):
        suggestions = self.client.get("/api/v2/destination-suggestions?q=valley")
        attractions = self.client.get("/api/v2/destinations/kashmir/attractions")
        providers = self.client.get("/health/providers")
        metadata = self.client.get("/api/v2/meta")
        self.app.config["WEATHER_PROVIDER_ENABLED"] = False
        weather = self.client.get("/api/v2/destinations/kashmir/weather")
        self.assertEqual(suggestions.status_code, 200)
        self.assertGreaterEqual(len(suggestions.get_json()["items"]), 1)
        self.assertEqual(attractions.status_code, 200)
        self.assertFalse(attractions.get_json()["configured"])
        self.assertEqual(providers.status_code, 200)
        self.assertEqual(providers.get_json()["places"], "disabled")
        self.assertEqual(metadata.get_json()["providers"]["attractions"], "disabled")
        self.assertEqual(weather.status_code, 503)

    def test_admin_destination_management_and_aggregated_insights(self):
        payload = {
            "name": "Test Valley",
            "state": "Himachal Pradesh",
            "description": "A quiet test destination for validating managed catalogue updates.",
            "price": 19000,
            "duration": "4 days",
            "category": "Nature",
            "image": "download 3.jpg",
            "latitude": 32.55,
            "longitude": 76.05,
            "timezone": "Asia/Kolkata",
            "data_source": "admin",
        }
        denied = self.client.put("/api/v2/admin/destinations/test-valley", json=payload)
        created = self.client.put(
            "/api/v2/admin/destinations/test-valley",
            headers={"X-Admin-Token": "admin-secret"},
            json=payload,
        )
        listed = self.client.get(
            "/api/v2/admin/destinations?source=admin",
            headers={"X-Admin-Token": "admin-secret"},
        )
        cache_stats = self.client.get(
            "/api/v2/admin/provider-cache",
            headers={"X-Admin-Token": "admin-secret"},
        )
        admin_summary = self.client.get(
            "/api/v2/admin/summary",
            headers={"X-Admin-Token": "admin-secret"},
        )
        admin_bookings = self.client.get(
            "/api/v2/admin/bookings",
            headers={"X-Admin-Token": "admin-secret"},
        )
        contact_messages = self.client.get(
            "/api/v2/admin/contact-messages",
            headers={"X-Admin-Token": "admin-secret"},
        )
        audit_logs = self.client.get(
            "/api/v2/admin/audit",
            headers={"X-Admin-Token": "admin-secret"},
        )
        bulk = self.client.post(
            "/api/v2/admin/destinations/bulk",
            headers={"X-Admin-Token": "admin-secret"},
            json={"items": [
                {"slug": "test-valley", **payload},
                {"slug": "second-valley", **{**payload, "name": "Second Test Valley"}},
            ]},
        )
        cache_clear = self.client.post(
            "/api/v2/admin/provider-cache/clear",
            headers={"X-Admin-Token": "admin-secret"},
        )
        self.app.config["WEATHER_PROVIDER_ENABLED"] = False
        insights = self.client.get("/api/v2/destinations/test-valley/insights")
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.get_json()["data_source"], "admin")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()["total"], 1)
        self.assertEqual(listed.headers["X-Total-Count"], "1")
        self.assertEqual(listed.headers["X-Total-Pages"], "1")
        self.assertEqual(cache_stats.status_code, 200)
        self.assertEqual(cache_stats.get_json()["total_entries"], 0)
        self.assertEqual(admin_summary.status_code, 200)
        self.assertEqual(admin_summary.get_json()["approved_reviews"], 0)
        self.assertEqual(admin_summary.get_json()["unread_contact_messages"], 0)
        self.assertEqual(admin_summary.get_json()["pending_cancellations"], 0)
        self.assertEqual(admin_bookings.status_code, 200)
        self.assertEqual(admin_bookings.get_json()["total"], 0)
        self.assertEqual(admin_bookings.headers["X-Total-Count"], "0")
        self.assertEqual(contact_messages.status_code, 200)
        self.assertEqual(contact_messages.get_json()["total"], 0)
        self.assertGreaterEqual(audit_logs.get_json()["total"], 1)
        self.assertEqual(bulk.status_code, 201)
        self.assertEqual(bulk.get_json()["processed"], 2)
        self.assertEqual(cache_clear.status_code, 200)
        self.assertEqual(cache_clear.get_json()["removed_entries"], 0)
        self.assertEqual(insights.status_code, 200)
        self.assertIsNone(insights.get_json()["weather"])
        self.assertFalse(insights.get_json()["attractions"]["configured"])

    def test_destination_news_endpoint_returns_safety_signal(self):
        payload = {
            "destination": "Snow Valley, Kashmir",
            "query": "Snow Valley, Kashmir Jammu & Kashmir",
            "provider": "gdelt",
            "configured": True,
            "cached": False,
            "stale": False,
            "safety_status": "restricted",
            "safety_label": "Potential restriction or hazard reported",
            "safety_notice": "Recent headlines contain restriction or hazard signals.",
            "signals": ["landslide"],
            "items": [
                {
                    "provider": "gdelt",
                    "external_id": "https://news.example/story",
                    "title": "Road closure reported near Kashmir after landslide",
                    "source": "news.example",
                    "url": "https://news.example/story",
                    "published_at": "2027-01-01T09:00:00+00:00",
                    "summary": None,
                }
            ],
        }
        with patch("travel_app.api_v2.NewsService.get_destination_news", return_value=payload):
            response = self.client.get("/api/v2/destinations/kashmir/news")
        search_payload = {**payload, "destination": "Kashmir", "query": "Kashmir"}
        with patch("travel_app.api_v2.NewsService.search", return_value=search_payload):
            search_response = self.client.get("/api/v2/news/search?q=Kashmir")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["safety_status"], "restricted")
        self.assertEqual(response.get_json()["items"][0]["source"], "news.example")
        self.assertEqual(search_response.status_code, 200)
        self.assertEqual(search_response.get_json()["query"], "Kashmir")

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
        with patch("travel_app.routes.notify_booking_status_changed") as notify:
            updated = self.client.post(
                f"/api/admin/bookings/{booking_id}/status",
                headers={"X-Admin-Token": "admin-secret"},
                json={"status": "confirmed"},
            )
        notify.assert_called_once()
        exported = self.client.get(
            "/admin/bookings.csv", headers={"X-Admin-Token": "admin-secret"}
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["status"], "confirmed")
        self.assertEqual(exported.status_code, 200)
        self.assertIn(b"reference,full_name", exported.data)

    def test_admin_dashboard_shows_latest_payment_status(self):
        created = self.client.post(
            "/api/v2/bookings",
            headers={"Idempotency-Key": "dashboard-payment-1"},
            json={
                "destination_id": 1,
                "full_name": "Aarav Sharma",
                "email": "dashboard-payment@example.com",
                "phone": "+91 98765 43210",
                "travelers": 2,
                "departure_date": (date.today() + timedelta(days=45)).isoformat(),
                "notes": "Show payment state in the dashboard.",
            },
        )
        self.assertEqual(created.status_code, 201)
        with self.app.app_context():
            booking_id = created.get_json()["id"]
            db = get_db()
            db.execute(
                """
                INSERT INTO payment_orders
                    (booking_id, provider, provider_order_id, receipt, amount, currency, status,
                     refunded_amount, created_at, updated_at)
                VALUES (?, 'razorpay', ?, ?, 3700000, 'INR', 'partially_refunded',
                        100000, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (booking_id, f"order_dashboard_{booking_id}", f"receipt_dashboard_{booking_id}"),
            )
            db.commit()
        dashboard = self.client.get(
            "/admin/bookings", headers={"X-Admin-Token": "admin-secret"}
        )
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"partially refunded", dashboard.data)
        self.assertIn(b"refunded &#8377;1,000", dashboard.data)

    def test_api_filters_and_paginates(self):
        response = self.client.get("/api/destinations?q=Kashmir&limit=1&page=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()), 1)
        self.assertEqual(response.headers["X-Total-Count"], "1")
        self.assertEqual(response.headers["X-Page"], "1")

        paged = self.client.get("/api/v2/destinations?limit=2&page=2")
        self.assertEqual(paged.status_code, 200)
        self.assertIn('rel="prev"', paged.headers["Link"])
        self.assertIn('rel="next"', paged.headers["Link"])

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
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
        self.assertIn("challenges.cloudflare.com", response.headers["Content-Security-Policy"])
        metrics = self.client.get("/metrics")
        self.assertEqual(metrics.status_code, 200)
        self.assertIn(b"roamly_requests_total", metrics.data)
        ready = self.client.get("/health/ready")
        self.assertEqual(ready.get_json()["environment"], "development")
        self.assertGreaterEqual(ready.get_json()["uptime_seconds"], 0)

    def test_production_configuration_fails_without_required_secrets(self):
        with self.assertRaises(RuntimeError):
            create_app(
                {
                    "ENVIRONMENT": "production",
                    "SECRET_KEY": "too-short",
                    "ADMIN_TOKEN": "also-short",
                    "DATABASE": self.db_path,
                }
            )

    def test_production_configuration_rejects_wildcard_hosts(self):
        with self.assertRaises(RuntimeError):
            create_app(
                {
                    "ENVIRONMENT": "production",
                    "SECRET_KEY": "a" * 40,
                    "ADMIN_TOKEN": "b" * 20,
                    "ALLOWED_HOSTS": ["*"],
                    "CONTACT_EMAIL": "ops@roamly.test",
                    "DATABASE": self.db_path,
                }
            )

    def test_production_configuration_rejects_url_hosts(self):
        with self.assertRaises(RuntimeError):
            create_app(
                {
                    "ENVIRONMENT": "production",
                    "SECRET_KEY": "a" * 40,
                    "ADMIN_TOKEN": "b" * 20,
                    "ALLOWED_HOSTS": ["https://roamly.test"],
                    "CONTACT_EMAIL": "ops@roamly.test",
                    "DATABASE": self.db_path,
                }
            )

    def test_production_configuration_requires_real_contact_email(self):
        with self.assertRaises(RuntimeError):
            create_app(
                {
                    "ENVIRONMENT": "production",
                    "SECRET_KEY": "a" * 40,
                    "ADMIN_TOKEN": "b" * 20,
                    "ALLOWED_HOSTS": ["roamly.test"],
                    "CONTACT_EMAIL": "hello@roamly.example",
                    "DATABASE": self.db_path,
                }
            )

    def test_production_configuration_requires_turnstile_keys_when_enabled(self):
        with self.assertRaises(RuntimeError):
            create_app(
                {
                    "ENVIRONMENT": "production",
                    "SECRET_KEY": "a" * 40,
                    "ADMIN_TOKEN": "b" * 20,
                    "ALLOWED_HOSTS": ["roamly.test"],
                    "CONTACT_EMAIL": "ops@roamly.test",
                    "TURNSTILE_ENABLED": True,
                    "DATABASE": self.db_path,
                }
            )

    def test_api_rate_limit_returns_retry_metadata(self):
        self.app.config["RATE_LIMIT_PER_MINUTE"] = 1
        self.assertEqual(self.client.get("/api/v2/meta").status_code, 200)
        limited = self.client.get("/api/v2/meta")
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers["Retry-After"], "60")
        self.assertEqual(limited.headers["X-RateLimit-Remaining"], "0")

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

    def test_public_form_honeypot_blocks_booking_and_contact(self):
        booking_payload = self.booking_payload(email="bot@example.com")
        booking_payload["website"] = "https://spam.example"
        blocked_booking = self.client.post("/book", data=booking_payload)
        blocked_contact = self.client.post(
            "/contact",
            data={
                "_csrf": self.csrf_token(),
                "website": "https://spam.example",
                "full_name": "Aarav Sharma",
                "email": "bot@example.com",
                "subject": "Spam",
                "message": "This automated message should not be stored.",
            },
        )
        self.assertEqual(blocked_booking.status_code, 400)
        self.assertEqual(blocked_contact.status_code, 400)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) AS count FROM bookings").fetchone()["count"], 0)
            self.assertEqual(get_db().execute("SELECT COUNT(*) AS count FROM contact_messages").fetchone()["count"], 0)

    def test_turnstile_enabled_api_requires_a_token(self):
        self.app.config["TURNSTILE_ENABLED"] = True
        response = self.client.post(
            "/api/v2/contact",
            json={
                "full_name": "Aarav Sharma",
                "email": "aarav@example.com",
                "message": "This request should require human verification.",
            },
        )
        self.assertEqual(response.status_code, 400)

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

    def test_database_initialization(self):
        with self.app.app_context():
            count = get_db().execute("SELECT COUNT(*) AS count FROM destinations").fetchone()["count"]
        self.assertEqual(count, 8)

    def test_availability_capacity_blocks_and_releases_booking_slots(self):
        departure = (date.today() + timedelta(days=45)).isoformat()
        configured = self.client.put(
            "/api/v2/admin/availability",
            headers={"X-Admin-Token": "admin-secret"},
            json={"destination_id": 1, "departure_date": departure, "capacity": 2},
        )
        self.assertEqual(configured.status_code, 200)
        first = self.client.post(
            "/api/v2/bookings",
            json={
                "destination_id": 1,
                "full_name": "Aarav Sharma",
                "email": "capacity-one@example.com",
                "phone": "+91 98765 43210",
                "travelers": 2,
                "departure_date": departure,
                "notes": "Please keep the route relaxed.",
            },
        )
        second = self.client.post(
            "/api/v2/bookings",
            json={
                "destination_id": 1,
                "full_name": "Meera Sharma",
                "email": "capacity-two@example.com",
                "phone": "+91 98765 43211",
                "travelers": 1,
                "departure_date": departure,
                "notes": "A short test request.",
            },
        )
        availability = self.client.get(f"/api/v2/availability?destination_id=1&departure_date={departure}")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(availability.get_json()["available_travelers"], 0)
        released = self.client.post(
            "/api/v2/admin/bookings/1/status",
            headers={"X-Admin-Token": "admin-secret"},
            json={"status": "cancelled"},
        )
        availability_after_release = self.client.get(f"/api/v2/availability?destination_id=1&departure_date={departure}")
        self.assertEqual(released.status_code, 200)
        self.assertEqual(availability_after_release.get_json()["available_travelers"], 2)


if __name__ == "__main__":
    unittest.main()
