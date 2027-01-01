"""FastAPI liveness and readiness probes."""

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .db import close_db, get_db
from .schemas import HealthOut, ProviderHealthOut

def close_health_db():
    try:
        yield
    finally:
        close_db()


router = APIRouter(tags=["health"], dependencies=[Depends(close_health_db)])


@router.get("/health/live", response_model=HealthOut, summary="Check process liveness")
def live(request: Request):
    return HealthOut(
        status="ok",
        version=request.app.config["APP_VERSION"],
        environment=request.app.config.get("ENVIRONMENT"),
        uptime_seconds=max(0, int(time.monotonic() - request.app.state.started_monotonic)),
    )


@router.get("/health/ready", response_model=HealthOut, summary="Check database readiness")
def ready(request: Request):
    try:
        get_db().execute("SELECT 1").fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return HealthOut(
        status="ok",
        version=request.app.config["APP_VERSION"],
        database="ok",
        environment=request.app.config.get("ENVIRONMENT"),
        uptime_seconds=max(0, int(time.monotonic() - request.app.state.started_monotonic)),
    )


@router.get("/health/providers", response_model=ProviderHealthOut, summary="Check provider configuration")
def provider_health(request: Request):
    config = request.app.config
    return ProviderHealthOut(
        weather="configured" if config.get("WEATHER_PROVIDER_ENABLED") else "disabled",
        attractions="configured" if config.get("OPENTRIPMAP_API_KEY") else "disabled",
        places="configured" if config.get("GOOGLE_PLACES_API_KEY") else "disabled",
        news="configured" if config.get("NEWS_PROVIDER_ENABLED") else "disabled",
        payments="configured" if config.get("RAZORPAY_ENABLED") and config.get("RAZORPAY_KEY_ID") and config.get("RAZORPAY_KEY_SECRET") else "disabled",
    )


@router.get("/metrics", include_in_schema=False, response_class=PlainTextResponse)
def metrics(request: Request):
    values = request.app.state.metrics
    requests_total = values["requests_total"]
    average_duration = values["request_duration_ms_sum"] / requests_total if requests_total else 0
    body = "\n".join(
        (
            "# HELP roamly_requests_total Total HTTP requests handled by this process.",
            "# TYPE roamly_requests_total counter",
            f"roamly_requests_total {requests_total}",
            "# HELP roamly_responses_5xx_total Total HTTP 5xx responses.",
            "# TYPE roamly_responses_5xx_total counter",
            f"roamly_responses_5xx_total {values['responses_5xx_total']}",
            "# HELP roamly_request_duration_ms_average Average request duration in milliseconds.",
            "# TYPE roamly_request_duration_ms_average gauge",
            f"roamly_request_duration_ms_average {average_duration:.2f}",
            "# HELP roamly_last_request_timestamp_seconds Unix timestamp of the latest completed request.",
            "# TYPE roamly_last_request_timestamp_seconds gauge",
            f"roamly_last_request_timestamp_seconds {values['last_request_timestamp']}",
        )
    )
    return PlainTextResponse(body + "\n", media_type="text/plain; version=0.0.4")
