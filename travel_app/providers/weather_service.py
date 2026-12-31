"""Application service for cached destination forecasts."""

from dataclasses import asdict

from ..db import read_latest_provider_cache, read_provider_cache, write_provider_cache
from .http_client import ProviderHTTPError
from .open_meteo import OpenMeteoClient


class WeatherService:
    def __init__(self, *, enabled=True, timeout=5.0, cache_ttl=1800, client=None):
        self.enabled = enabled
        self.cache_ttl = cache_ttl
        self.client = client or OpenMeteoClient(timeout=timeout)

    def get_forecast(self, destination):
        if not self.enabled or destination["latitude"] is None or destination["longitude"] is None:
            return None
        cache_key = f"weather:{destination['slug']}"
        cached = read_provider_cache(cache_key, max_age_seconds=self.cache_ttl)
        if cached is not None:
            cached["cached"] = True
            return cached
        try:
            forecast = self.client.forecast(
                destination["latitude"],
                destination["longitude"],
                timezone=destination["timezone"] or "auto",
            )
        except ProviderHTTPError:
            stale = read_latest_provider_cache(cache_key)
            if stale is not None:
                stale["cached"] = True
                stale["stale"] = True
                return stale
            return None
        payload = {
            "destination": destination["name"],
            "provider": forecast.provider,
            "timezone": forecast.timezone,
            "cached": False,
            "days": [asdict(day) for day in forecast.days],
        }
        write_provider_cache(cache_key, forecast.provider, payload)
        return payload
