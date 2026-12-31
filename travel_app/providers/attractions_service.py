"""Application service for optional OpenTripMap attractions."""

from dataclasses import asdict

from ..db import read_latest_provider_cache, read_provider_cache, write_provider_cache
from .http_client import ProviderHTTPError
from .opentripmap import OpenTripMapClient


class AttractionsService:
    def __init__(self, *, api_key=None, base_url=None, timeout=5.0, cache_ttl=1800, client=None):
        self.cache_ttl = cache_ttl
        self.client = client or OpenTripMapClient(
            api_key=api_key,
            base_url=base_url or "https://api.opentripmap.com/0.1/en/places",
            timeout=timeout,
        )

    def get_attractions(self, destination):
        configured = bool(self.client.api_key)
        empty = {
            "destination": destination["name"],
            "provider": self.client.provider_name,
            "configured": configured,
            "cached": False,
            "items": [],
        }
        if not configured or destination["latitude"] is None or destination["longitude"] is None:
            return empty
        cache_key = f"attractions:{destination['slug']}"
        cached = read_provider_cache(cache_key, max_age_seconds=self.cache_ttl)
        if cached is not None:
            cached["cached"] = True
            return cached
        try:
            attractions = self.client.attractions(destination["latitude"], destination["longitude"])
        except ProviderHTTPError:
            stale = read_latest_provider_cache(cache_key)
            if stale is not None:
                stale["cached"] = True
                stale["stale"] = True
                return stale
            return empty
        payload = {
            "destination": destination["name"],
            "provider": self.client.provider_name,
            "configured": True,
            "cached": False,
            "items": [asdict(item) for item in attractions or ()],
        }
        write_provider_cache(cache_key, self.client.provider_name, payload)
        return payload
