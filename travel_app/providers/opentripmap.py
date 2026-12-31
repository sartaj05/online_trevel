"""OpenTripMap points-of-interest adapter."""

from urllib.parse import urlencode

from .http_client import fetch_json
from .models import Attraction


class OpenTripMapClient:
    provider_name = "opentripmap"

    def __init__(self, *, api_key=None, base_url="https://api.opentripmap.com/0.1/en/places", timeout=5.0):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def attractions(self, latitude, longitude, *, radius=50000, limit=6):
        if not self.api_key:
            return None
        query = urlencode(
            {
                "apikey": self.api_key,
                "radius": min(max(radius, 1000), 100000),
                "limit": min(max(limit, 1), 20),
                "offset": 0,
                "lon": longitude,
                "lat": latitude,
                "rate": 2,
                "format": "json",
            }
        )
        payload = fetch_json(f"{self.base_url}/radius?{query}", timeout=self.timeout)
        return tuple(
            Attraction(
                provider=self.provider_name,
                external_id=str(item.get("xid", "")),
                name=item.get("name") or "Unnamed place",
                description=item.get("kinds") or "Point of interest",
                latitude=(item.get("point") or {}).get("lat"),
                longitude=(item.get("point") or {}).get("lon"),
                rating=None,
                image_url=None,
                source_url=item.get("otm"),
            )
            for item in payload
            if item.get("name")
        )
