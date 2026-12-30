"""Environment-aware application configuration."""

import os


class BaseConfig:
    APP_VERSION = os.environ.get("ROAMLY_APP_VERSION", "3.0.0")
    CORS_ORIGINS = [origin.strip() for origin in os.environ.get("ROAMLY_CORS_ORIGINS", "").split(",") if origin.strip()]
    RATE_LIMIT_PER_MINUTE = int(os.environ.get("ROAMLY_RATE_LIMIT_PER_MINUTE", "120"))
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-this-in-production")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("ROAMLY_SECURE_COOKIES", "0") == "1"
    MAX_CONTENT_LENGTH = 64 * 1024
    ENVIRONMENT = "development"
    ADMIN_TOKEN = os.environ.get("ROAMLY_ADMIN_TOKEN")


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class TestingConfig(BaseConfig):
    TESTING = True
    ENVIRONMENT = "testing"


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
}
