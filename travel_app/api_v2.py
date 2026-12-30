"""Native FastAPI v2 endpoints with typed OpenAPI contracts."""

from fastapi import APIRouter, Query, Request

from .db import get_db
from .schemas import DestinationOut, DestinationPage

router = APIRouter(prefix="/api/v2", tags=["destinations"])


@router.get("/destinations", response_model=DestinationPage, summary="List destinations")
def list_destinations_v2(
    request: Request,
    q: str = Query(default="", max_length=120),
    category: str = Query(default="", max_length=60),
    limit: int = Query(default=20, ge=1, le=50),
    page: int = Query(default=1, ge=1),
):
    del request
    conditions = []
    parameters = []
    if q.strip():
        conditions.append("(name LIKE ? OR state LIKE ? OR description LIKE ?)")
        value = f"%{q.strip()}%"
        parameters.extend([value, value, value])
    if category.strip():
        conditions.append("LOWER(category) = LOWER(?)")
        parameters.append(category.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) AS count FROM destinations {where}", parameters).fetchone()["count"]
    rows = db.execute(
        f"SELECT * FROM destinations {where} ORDER BY id LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    return DestinationPage(
        items=[DestinationOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )
