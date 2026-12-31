"""Open-Meteo forecast adapter."""

from urllib.parse import urlencode

from .http_client import fetch_json
from .models import WeatherDay, WeatherForecast


class OpenMeteoClient:
    provider_name = "open-meteo"

    def __init__(self, *, base_url="https://api.open-meteo.com/v1/forecast", timeout=5.0):
        self.base_url = base_url
        self.timeout = timeout

    def forecast(self, latitude, longitude, *, timezone="auto", days=5):
        query = urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "timezone": timezone,
                "forecast_days": max(1, min(days, 7)),
                "daily": "weather_code,temperature_2m_min,temperature_2m_max,precipitation_probability_max",
            }
        )
        payload = fetch_json(f"{self.base_url}?{query}", timeout=self.timeout)
        daily = payload.get("daily") or {}
        dates = daily.get("time") or []
        codes = daily.get("weather_code") or []
        minimums = daily.get("temperature_2m_min") or []
        maximums = daily.get("temperature_2m_max") or []
        precipitation = daily.get("precipitation_probability_max") or []
        forecast_days = []
        for index, day in enumerate(dates):
            forecast_days.append(
                WeatherDay(
                    date=day,
                    weather_code=codes[index] if index < len(codes) else None,
                    minimum_celsius=minimums[index] if index < len(minimums) else None,
                    maximum_celsius=maximums[index] if index < len(maximums) else None,
                    precipitation_probability=precipitation[index] if index < len(precipitation) else None,
                )
            )
        return WeatherForecast(
            provider=self.provider_name,
            timezone=payload.get("timezone") or timezone,
            days=tuple(forecast_days),
        )
