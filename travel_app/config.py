"""Environment-aware application configuration."""

import os


class BaseConfig:
    APP_VERSION = os.environ.get("ROAMLY_APP_VERSION", "3.0.0")
    LOG_FORMAT = os.environ.get("ROAMLY_LOG_FORMAT", "json" if os.environ.get("ROAMLY_ENV") == "production" else "text").lower()
    LOG_LEVEL = os.environ.get("ROAMLY_LOG_LEVEL", "INFO").upper()
    TURNSTILE_ENABLED = os.environ.get("ROAMLY_TURNSTILE_ENABLED", "0") == "1"
    TURNSTILE_SITE_KEY = os.environ.get("ROAMLY_TURNSTILE_SITE_KEY", "")
    TURNSTILE_SECRET_KEY = os.environ.get("ROAMLY_TURNSTILE_SECRET_KEY", "")
    TURNSTILE_VERIFY_URL = os.environ.get(
        "ROAMLY_TURNSTILE_VERIFY_URL", "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    )
    TURNSTILE_TIMEOUT_SECONDS = float(os.environ.get("ROAMLY_TURNSTILE_TIMEOUT_SECONDS", "5"))
    CORS_ORIGINS = [origin.strip() for origin in os.environ.get("ROAMLY_CORS_ORIGINS", "").split(",") if origin.strip()]
    ALLOWED_HOSTS = [host.strip() for host in os.environ.get("ROAMLY_ALLOWED_HOSTS", "*").split(",") if host.strip()] or ["*"]
    RATE_LIMIT_PER_MINUTE = int(os.environ.get("ROAMLY_RATE_LIMIT_PER_MINUTE", "120"))
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-this-in-production")
    CONTACT_EMAIL = os.environ.get("ROAMLY_CONTACT_EMAIL", "hello@roamly.example")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("ROAMLY_SECURE_COOKIES", "0") == "1"
    MAX_CONTENT_LENGTH = 64 * 1024
    ENVIRONMENT = "development"
    ADMIN_TOKEN = os.environ.get("ROAMLY_ADMIN_TOKEN")
    DATABASE_URL = os.environ.get("ROAMLY_DATABASE_URL", "")
    PROVIDER_HTTP_TIMEOUT_SECONDS = float(os.environ.get("ROAMLY_PROVIDER_TIMEOUT_SECONDS", "5"))
    PROVIDER_CACHE_TTL_SECONDS = int(os.environ.get("ROAMLY_PROVIDER_CACHE_TTL_SECONDS", "1800"))
    NEWS_PROVIDER_ENABLED = os.environ.get("ROAMLY_NEWS_PROVIDER_ENABLED", "1") == "1"
    NEWS_PROVIDER_BASE_URL = os.environ.get(
        "ROAMLY_NEWS_PROVIDER_BASE_URL", "https://api.gdeltproject.org/api/v2/doc/doc"
    )
    NEWS_PROVIDER_TIMESPAN_DAYS = int(os.environ.get("ROAMLY_NEWS_PROVIDER_TIMESPAN_DAYS", "7"))
    NEWS_PROVIDER_MAX_RECORDS = int(os.environ.get("ROAMLY_NEWS_PROVIDER_MAX_RECORDS", "6"))
    EMAIL_ENABLED = os.environ.get("ROAMLY_EMAIL_ENABLED", "0") == "1"
    SMTP_HOST = os.environ.get("ROAMLY_SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("ROAMLY_SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("ROAMLY_SMTP_USERNAME", "")
    SMTP_PASSWORD = os.environ.get("ROAMLY_SMTP_PASSWORD", "")
    SMTP_STARTTLS = os.environ.get("ROAMLY_SMTP_STARTTLS", "1") == "1"
    EMAIL_FROM = os.environ.get("ROAMLY_EMAIL_FROM", "")
    EMAIL_TO = os.environ.get("ROAMLY_EMAIL_TO", "")
    EMAIL_TIMEOUT_SECONDS = float(os.environ.get("ROAMLY_EMAIL_TIMEOUT_SECONDS", "10"))
    RAZORPAY_ENABLED = os.environ.get("ROAMLY_RAZORPAY_ENABLED", "0") == "1"
    RAZORPAY_KEY_ID = os.environ.get("ROAMLY_RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET = os.environ.get("ROAMLY_RAZORPAY_KEY_SECRET", "")
    RAZORPAY_WEBHOOK_ENABLED = os.environ.get("ROAMLY_RAZORPAY_WEBHOOK_ENABLED", "0") == "1"
    RAZORPAY_WEBHOOK_SECRET = os.environ.get("ROAMLY_RAZORPAY_WEBHOOK_SECRET", "")
    RAZORPAY_API_BASE_URL = os.environ.get("ROAMLY_RAZORPAY_API_BASE_URL", "https://api.razorpay.com/v1")
    RAZORPAY_CURRENCY = os.environ.get("ROAMLY_RAZORPAY_CURRENCY", "INR").upper()
    RAZORPAY_TIMEOUT_SECONDS = float(os.environ.get("ROAMLY_RAZORPAY_TIMEOUT_SECONDS", "10"))
    WEATHER_PROVIDER_ENABLED = os.environ.get("ROAMLY_WEATHER_PROVIDER_ENABLED", "1") == "1"
    OPENTRIPMAP_API_KEY = os.environ.get("OPENTRIPMAP_API_KEY")
    OPENTRIPMAP_BASE_URL = os.environ.get(
        "OPENTRIPMAP_BASE_URL", "https://api.opentripmap.com/0.1/en/places"
    )
    GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY")
    GOOGLE_PLACES_BASE_URL = os.environ.get(
        "GOOGLE_PLACES_BASE_URL", "https://places.googleapis.com/v1"
    )


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class ProductionConfig(BaseConfig):
    DEBUG = False
    ENVIRONMENT = "production"
    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    SESSION_COOKIE_SECURE = True
    ADMIN_TOKEN = os.environ.get("ROAMLY_ADMIN_TOKEN", "")
    CONTACT_EMAIL = os.environ.get("ROAMLY_CONTACT_EMAIL", "")


class TestingConfig(BaseConfig):
    TESTING = True
    ENVIRONMENT = "testing"


CONFIGS = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
