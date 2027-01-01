"""Provider-neutral models.

The rest of the application consumes these small models instead of depending on
the response shape of a specific vendor.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class WeatherDay:
    date: str
    weather_code: int | None
    minimum_celsius: float | None
    maximum_celsius: float | None
    precipitation_probability: int | None


@dataclass(frozen=True)
class WeatherForecast:
    provider: str
    timezone: str
    days: tuple[WeatherDay, ...]


@dataclass(frozen=True)
class Attraction:
    provider: str
    external_id: str
    name: str
    description: str
    latitude: float | None
    longitude: float | None
    rating: float | None
    image_url: str | None
    source_url: str | None


@dataclass(frozen=True)
class PlaceSuggestion:
    provider: str
    external_id: str
    name: str
    address: str
    latitude: float | None
    longitude: float | None
    map_url: str | None


@dataclass(frozen=True)
class NewsArticle:
    provider: str
    external_id: str
    title: str
    source: str
    url: str
    published_at: str
    summary: str | None = None
