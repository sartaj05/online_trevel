"""Google Places API (New) text-search adapter."""

from .http_client import fetch_json
from .models import PlaceSuggestion


class GooglePlacesClient:
    provider_name = "google-places"

    def __init__(self, *, api_key=None, base_url="https://places.googleapis.com/v1", timeout=5.0):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def search_text(self, query, *, page_size=5):
        if not self.api_key:
            return None
        payload = fetch_json(
            f"{self.base_url}/places:searchText",
            headers={
                "X-Goog-Api-Key": self.api_key,
                "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,places.location,places.googleMapsUri",
            },
            payload={"textQuery": query, "pageSize": min(max(page_size, 1), 10), "languageCode": "en"},
            timeout=self.timeout,
        )
        results = []
        for place in payload.get("places", []):
            location = place.get("location") or {}
            display_name = place.get("displayName") or {}
            results.append(
                PlaceSuggestion(
                    provider=self.provider_name,
                    external_id=place.get("id", ""),
                    name=display_name.get("text") or "Unnamed place",
                    address=place.get("formattedAddress") or "",
                    latitude=location.get("latitude"),
                    longitude=location.get("longitude"),
                    map_url=place.get("googleMapsUri"),
                )
            )
        return tuple(results)
