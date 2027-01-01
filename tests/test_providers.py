import json
import unittest
from unittest.mock import patch

from travel_app.providers.google_places import GooglePlacesClient
from travel_app.providers.news import GDELTNewsClient
from travel_app.providers.news_service import classify_safety_signals
from travel_app.providers.open_meteo import OpenMeteoClient
from travel_app.providers.opentripmap import OpenTripMapClient


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class ProviderClientTestCase(unittest.TestCase):
    @patch("travel_app.providers.http_client.urlopen")
    def test_open_meteo_normalizes_daily_forecast(self, urlopen):
        urlopen.return_value = FakeResponse(
            {
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2026-12-30"],
                    "weather_code": [2],
                    "temperature_2m_min": [12.5],
                    "temperature_2m_max": [23.2],
                    "precipitation_probability_max": [20],
                },
            }
        )
        result = OpenMeteoClient().forecast(25.5, 91.8, timezone="Asia/Kolkata", days=7)
        self.assertEqual(result.timezone, "Asia/Kolkata")
        self.assertEqual(result.days[0].weather_code, 2)
        self.assertEqual(result.days[0].maximum_celsius, 23.2)
        self.assertIn("forecast_days=7", urlopen.call_args.args[0].full_url)

    def test_optional_clients_do_not_call_network_without_keys(self):
        self.assertIsNone(OpenTripMapClient().attractions(25.5, 91.8))
        self.assertIsNone(GooglePlacesClient().search_text("Shillong"))

    @patch("travel_app.providers.http_client.urlopen")
    def test_google_places_normalizes_text_search(self, urlopen):
        urlopen.return_value = FakeResponse(
            {
                "places": [
                    {
                        "id": "place-1",
                        "displayName": {"text": "Shillong"},
                        "formattedAddress": "Shillong, Meghalaya, India",
                        "location": {"latitude": 25.5788, "longitude": 91.8933},
                        "googleMapsUri": "https://maps.google.com/?q=Shillong",
                    }
                ]
            }
        )
        result = GooglePlacesClient(api_key="test-key").search_text("Shillong")
        self.assertEqual(result[0].name, "Shillong")
        self.assertEqual(result[0].latitude, 25.5788)
        self.assertEqual(urlopen.call_args.args[0].method, "POST")

    @patch("travel_app.providers.http_client.urlopen")
    def test_gdelt_news_normalizes_articles_and_flags_hazards(self, urlopen):
        urlopen.return_value = FakeResponse(
            {
                "articles": [
                    {
                        "url": "https://news.example/kashmir-road-closure",
                        "title": "Road closure reported near Kashmir after landslide",
                        "domain": "news.example",
                        "seendate": "20270101T090000Z",
                    }
                ]
            }
        )
        result = GDELTNewsClient(base_url="https://news.example/doc").search("Kashmir")
        status, label, notice, signals = classify_safety_signals([result[0].__dict__])
        self.assertEqual(result[0].source, "news.example")
        self.assertEqual(result[0].published_at, "2027-01-01T09:00:00+00:00")
        self.assertEqual(status, "restricted")
        self.assertEqual(label, "Potential restriction or hazard reported")
        self.assertIn("landslide", signals)
        self.assertIn("mode=artlist", urlopen.call_args.args[0].full_url)


if __name__ == "__main__":
    unittest.main()
