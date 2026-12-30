"""Environment-aware application configuration."""

import os


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-this-in-production")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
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
