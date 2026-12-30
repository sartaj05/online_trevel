"""FastAPI liveness and readiness probes."""

import sqlite3

from fastapi import APIRouter, HTTPException, Request

from .db import get_db
from .schemas import HealthOut

router = APIRouter(tags=["health"])


@router.get("/health/live", response_model=HealthOut, summary="Check process liveness")
def live(request: Request):
    return HealthOut(status="ok", version=request.app.config["APP_VERSION"])


@router.get("/health/ready", response_model=HealthOut, summary="Check database readiness")
def ready(request: Request):
    try:
        get_db().execute("SELECT 1").fetchone()
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return HealthOut(status="ok", version=request.app.config["APP_VERSION"], database="ok")
