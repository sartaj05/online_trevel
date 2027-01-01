"""FastAPI application factory for Roamly."""

from contextlib import contextmanager
import logging
import os
import secrets
import time
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

from .compat import CompatRequest, build_template_environment, render_template, reset_context, set_context
from .config import CONFIGS
from .db import close_db, init_app as init_db_app
from .observability import configure_logging


def _error_code(status_code):
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        429: "rate_limited",
    }.get(status_code, "request_error")


def _config_values(config_name):
    config_class = CONFIGS.get(config_name, CONFIGS["development"])
    return {key: getattr(config_class, key) for key in dir(config_class) if key.isupper()}


def _validate_production_config(config):
    secret_key = str(config.get("SECRET_KEY") or "")
    admin_token = str(config.get("ADMIN_TOKEN") or "")
    if len(secret_key) < 32 or any(marker in secret_key.lower() for marker in ("change-this", "replace-with")):
        raise RuntimeError("Production requires SECRET_KEY with at least 32 non-placeholder characters")
    if len(admin_token) < 16 or any(marker in admin_token.lower() for marker in ("change-this", "replace-with")):
        raise RuntimeError("Production requires ROAMLY_ADMIN_TOKEN with at least 16 non-placeholder characters")

    allowed_hosts = [str(host).strip() for host in config.get("ALLOWED_HOSTS", []) if str(host).strip()]
    if not allowed_hosts or "*" in allowed_hosts:
        raise RuntimeError("Production requires ROAMLY_ALLOWED_HOSTS without a wildcard")
    invalid_hosts = [
        host
        for host in allowed_hosts
        if "//" in host or "/" in host or any(character.isspace() for character in host) or host.startswith(".")
    ]
    if invalid_hosts:
        raise RuntimeError("Production ROAMLY_ALLOWED_HOSTS must contain hostnames only")

    if not config.get("SESSION_COOKIE_SECURE"):
        raise RuntimeError("Production requires secure session cookies")
    for origin in config.get("CORS_ORIGINS", []):
        parsed_origin = urlsplit(origin)
        if parsed_origin.scheme != "https" or not parsed_origin.netloc or parsed_origin.path not in ("", "/"):
            raise RuntimeError("Production CORS origins must use HTTPS and contain only an origin")

    contact_email = str(config.get("CONTACT_EMAIL") or "").strip().lower()
    placeholder_markers = ("roamly.example", "example.com", "replace-with", "yourdomain")
    valid_contact_email = "@" in contact_email and "." in contact_email.rsplit("@", 1)[-1]
    if not valid_contact_email or any(marker in contact_email for marker in placeholder_markers):
        raise RuntimeError("Production requires ROAMLY_CONTACT_EMAIL with a real address")


def create_app(test_config=None):
    """Create and configure the FastAPI application."""

    config_values = _config_values(os.environ.get("ROAMLY_ENV", "development").lower())
    app = FastAPI(
        title="Roamly API",
        version=config_values["APP_VERSION"],
        description="Typed destination discovery, booking-request and travel support APIs for Roamly.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_tags=[
            {"name": "destinations", "description": "Destination discovery and filtering."},
            {"name": "booking", "description": "Booking rules and cancellation requests."},
            {"name": "reviews", "description": "Approved destination reviews."},
            {"name": "contact", "description": "Traveller contact messages."},
            {"name": "newsletter", "description": "Newsletter subscription actions."},
            {"name": "admin", "description": "Protected operational endpoints."},
            {"name": "health", "description": "Service liveness and readiness probes."},
            {"name": "system", "description": "API metadata and service information."},
        ],
    )
    app.config = config_values
    app.state.started_monotonic = time.monotonic()
    app.config["DATABASE"] = os.path.join(app.instance_path, "travel.sqlite3") if hasattr(app, "instance_path") else os.path.join("instance", "travel.sqlite3")
    if test_config:
        app.config.update(test_config)

    if app.config.get("ENVIRONMENT") == "production":
        _validate_production_config(app.config)
        if app.config.get("EMAIL_ENABLED"):
            missing_email = [
                name for name in ("SMTP_HOST", "EMAIL_FROM", "EMAIL_TO") if not app.config.get(name)
            ]
            if missing_email:
                raise RuntimeError(f"Production email configuration is incomplete: {', '.join(missing_email)}")
        if app.config.get("RAZORPAY_ENABLED"):
            missing_payment = [
                name for name in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET") if not app.config.get(name)
            ]
            if missing_payment:
                raise RuntimeError(f"Production Razorpay configuration is incomplete: {', '.join(missing_payment)}")
            if app.config.get("RAZORPAY_WEBHOOK_ENABLED") and not app.config.get("RAZORPAY_WEBHOOK_SECRET"):
                raise RuntimeError("Production Razorpay webhook configuration requires RAZORPAY_WEBHOOK_SECRET")
        if app.config.get("TURNSTILE_ENABLED"):
            missing_turnstile = [
                name for name in ("TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY") if not app.config.get(name)
            ]
            if missing_turnstile:
                raise RuntimeError(f"Production Turnstile configuration is incomplete: {', '.join(missing_turnstile)}")
    os.makedirs(os.path.dirname(app.config["DATABASE"]) or ".", exist_ok=True)
    app.state.templates = build_template_environment(os.path.join(os.path.dirname(__file__), "templates"))
    app.state.rate_limits = {}
    app.state.metrics = {
        "requests_total": 0,
        "responses_5xx_total": 0,
        "request_duration_ms_sum": 0.0,
        "last_request_timestamp": 0.0,
    }
    app.state.logger = configure_logging(app.config)
    init_db_app(app)
    app.add_middleware(
        SessionMiddleware,
        secret_key=app.config["SECRET_KEY"],
        same_site=app.config.get("SESSION_COOKIE_SAMESITE", "Lax").lower(),
        https_only=app.config.get("SESSION_COOKIE_SECURE", False),
    )
    if app.config.get("CORS_ORIGINS"):
        app.add_middleware(
            CORSMiddleware,
            allow_origins=app.config["CORS_ORIGINS"],
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=app.config.get("ALLOWED_HOSTS", ["*"]))

    @app.middleware("http")
    async def add_request_context(request: Request, call_next):
        request.state.request_id = secrets.token_hex(8)
        started_at = time.perf_counter()
        app.state.metrics["requests_total"] += 1
        rate_limit = app.config.get("RATE_LIMIT_PER_MINUTE", 120)
        rate_key = f"{request.client.host if request.client else 'unknown'}:{request.url.path}"
        current_time = time.monotonic()
        window_started, count = app.state.rate_limits.get(rate_key, (current_time, 0))
        if current_time - window_started >= 60:
            window_started, count = current_time, 0
        if request.url.path.startswith("/api/"):
            count += 1
            app.state.rate_limits[rate_key] = (window_started, count)
            if count > rate_limit:
                return JSONResponse(
                    {"error": {"code": "rate_limited", "message": "Too many API requests"}, "request_id": request.state.request_id},
                    status_code=429,
                    headers={
                        "Retry-After": "60",
                        "X-Request-ID": request.state.request_id,
                        "X-RateLimit-Limit": str(rate_limit),
                        "X-RateLimit-Remaining": "0",
                        "Cache-Control": "no-store",
                    },
                )
        try:
            response = await call_next(request)
        finally:
            close_db()
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self' 'unsafe-inline' https://checkout.razorpay.com https://challenges.cloudflare.com; connect-src 'self' https:; frame-src 'self' https://checkout.razorpay.com https://api.razorpay.com https://challenges.cloudflare.com; frame-ancestors 'self'; base-uri 'self'; form-action 'self' mailto:",
        )
        if app.config.get("ENVIRONMENT") == "production" or request.url.scheme == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started_at) * 1000:.2f}"
        if request.url.path.startswith("/api/"):
            response.headers["X-RateLimit-Limit"] = str(rate_limit)
            response.headers["X-RateLimit-Remaining"] = str(max(0, rate_limit - count))
        if request.url.path.startswith("/api/"):
            if request.url.path.startswith("/api/v2/"):
                response.headers["X-API-Version"] = "v2"
            elif request.url.path.startswith("/api/v1/"):
                response.headers["X-API-Version"] = "v1"
            else:
                response.headers["X-API-Version"] = "legacy"
            if request.url.path.startswith(("/api/v1/", "/api/v2/")) and "/admin/" not in request.url.path and request.method == "GET":
                response.headers.setdefault("Cache-Control", "public, max-age=60, stale-while-revalidate=300")
        if request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "public, max-age=86400")
        duration_ms = (time.perf_counter() - started_at) * 1000
        app.state.metrics["request_duration_ms_sum"] += duration_ms
        app.state.metrics["last_request_timestamp"] = time.time()
        if response.status_code >= 500:
            app.state.metrics["responses_5xx_total"] += 1
        app.state.logger.info(
            "request.completed",
            extra={
                "request_id": request.state.request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round(duration_ms, 2),
            },
        )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": {"code": _error_code(exc.status_code), "message": str(exc.detail)}, "request_id": getattr(request.state, "request_id", "unknown")}, status_code=exc.status_code)
        tokens = set_context(app, CompatRequest(request, b""))
        try:
            response = render_template("404.html")
            response.status_code = exc.status_code
            return response
        finally:
            reset_context(tokens)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(
            {
                "error": {"code": "validation_error", "message": "Request validation failed", "fields": jsonable_encoder(exc.errors())},
                "request_id": getattr(request.state, "request_id", "unknown"),
            },
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception):
        logging.getLogger("roamly").exception("Unhandled request error", exc_info=exc)
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": {"code": "internal_error", "message": "Unexpected server error"}, "request_id": getattr(request.state, "request_id", "unknown")}, status_code=500)
        tokens = set_context(app, CompatRequest(request, b""))
        try:
            return render_template("500.html")
        finally:
            reset_context(tokens)

    static_dir = os.path.join(os.path.dirname(__file__), "static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    from .routes import main
    from .api_v2 import router as api_v2_router
    from .health import router as health_router

    main.register(app)
    app.include_router(api_v2_router)
    app.include_router(health_router)

    @contextmanager
    def app_context():
        tokens = set_context(app, None)
        try:
            yield app
        finally:
            close_db()
            reset_context(tokens)

    app.app_context = app_context
    return app
