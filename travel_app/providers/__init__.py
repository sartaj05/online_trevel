"""External travel-provider adapters used by the FastAPI application."""

from .models import Attraction, PlaceSuggestion, WeatherDay, WeatherForecast

__all__ = ["Attraction", "PlaceSuggestion", "WeatherDay", "WeatherForecast"]
