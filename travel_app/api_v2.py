"""Native FastAPI v2 endpoints with typed OpenAPI contracts."""

from datetime import date, timedelta
import csv
import hashlib
import io
import json
import secrets

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from .db import clear_provider_cache, close_db, get_db, prune_provider_cache, release_booking_capacity, reserve_booking_capacity
from .email_service import notify_booking_created, notify_booking_status_changed, notify_contact_received
from .providers.attractions_service import AttractionsService
from .providers.google_places import GooglePlacesClient
from .providers.news_service import NewsService
from .providers.weather_service import WeatherService
from .razorpay_service import RazorpayError, RazorpayService, booking_payment_token, payment_amount_in_subunits
from .schemas import APIMetaOut, ActionOut, AdminBookingOut, AdminBookingPage, AdminCancellationOut, AdminCancellationPage, AdminNewsletterOut, AdminNewsletterPage, AdminPaymentOut, AdminPaymentPage, AdminReviewOut, AdminReviewPage, AdminReviewReportOut, AdminReviewReportPage, AdminSummaryOut, AdminTopDestinationOut, AttractionsOut, AuditLogOut, AuditLogPage, AvailabilityOut, AvailabilitySetIn, BookingCreateIn, BookingLookupIn, BookingLookupOut, BookingOut, BookingQuoteOut, BookingRulesOut, BookingStatusIn, BookingStatusOut, CacheClearOut, CachePruneOut, CancellationIn, CancellationOut, CancellationStatusIn, CancellationStatusOut, ContactIn, ContactMessageOut, ContactMessagePage, ContactOut, ContactStatusOut, DestinationAdminIn, DestinationBulkIn, DestinationBulkOut, DestinationCategoriesOut, DestinationDetailOut, DestinationFiltersOut, DestinationInsightsOut, DestinationNewsOut, DestinationOut, DestinationPage, DestinationRecommendationOut, DestinationRecommendationsOut, DestinationSearchOut, DestinationStatsOut, DestinationSuggestionsOut, NewsletterActionIn, PaymentAccessIn, PaymentFailureIn, PaymentOrderOut, PaymentRefundIn, PaymentRefundOut, PaymentStatusOut, PaymentVerifyIn, PaymentWebhookOut, PlaceSearchOut, ProviderCacheStatsOut, ReviewCreateIn, ReviewHelpfulOut, ReviewModerationIn, ReviewModerationOut, ReviewOut, ReviewPage, ReviewReportIn, ReviewReportOut, ReviewReportStatusIn, ReviewReportStatusOut, ReviewSummary, SavedTripActionOut, SavedTripOut, SavedTripPage, WeatherOut
from .turnstile_service import allow_public_form

def close_native_db():
    try:
        yield
    finally:
        close_db()


router = APIRouter(prefix="/api/v2", tags=["destinations"], dependencies=[Depends(close_native_db)])


def _write_admin_audit(action, entity_type, entity_id=None, details=None):
    get_db().execute(
        "INSERT INTO audit_logs (action, entity_type, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity_type, entity_id, json.dumps(details or {}, sort_keys=True)),
    )


def _set_pagination_headers(response, page, limit, total, pages):
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page"] = str(page)
    response.headers["X-Per-Page"] = str(limit)
    response.headers["X-Total-Pages"] = str(pages)


@router.get("/meta", response_model=APIMetaOut, tags=["system"], summary="Describe the API")
def api_meta(request: Request):
    config = request.app.config
    return APIMetaOut(
        name=request.app.title,
        version=request.app.version,
        api_version="v2",
        docs_url="/docs",
        providers={
            "weather": "configured" if config.get("WEATHER_PROVIDER_ENABLED") else "disabled",
            "attractions": "configured" if config.get("OPENTRIPMAP_API_KEY") else "disabled",
            "places": "configured" if config.get("GOOGLE_PLACES_API_KEY") else "disabled",
            "news": "configured" if config.get("NEWS_PROVIDER_ENABLED") else "disabled",
            "payments": "configured" if config.get("RAZORPAY_ENABLED") and config.get("RAZORPAY_KEY_ID") and config.get("RAZORPAY_KEY_SECRET") else "disabled",
        },
    )


def require_admin_v2(request: Request, x_admin_token: str = Header(default="")):
    configured = request.app.config.get("ADMIN_TOKEN")
    if not configured or not x_admin_token or not hmac.compare_digest(x_admin_token, configured):
        raise HTTPException(status_code=401, detail="Admin token is required")


@router.get("/destinations", response_model=DestinationPage, summary="List destinations")
def list_destinations_v2(
    request: Request,
    response: Response,
    q: str = Query(default="", max_length=120),
    category: str = Query(default="", max_length=60),
    min_price: int | None = Query(default=None, ge=0, le=10_000_000),
    max_price: int | None = Query(default=None, ge=0, le=10_000_000),
    sort: str = Query(default="featured", pattern="^(featured|price_asc|price_desc|name)$"),
    limit: int = Query(default=20, ge=1, le=50),
    page: int = Query(default=1, ge=1),
):
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status_code=422, detail="min_price cannot exceed max_price")
    conditions = []
    parameters = []
    if q.strip():
        conditions.append("(name LIKE ? OR state LIKE ? OR description LIKE ?)")
        value = f"%{q.strip()}%"
        parameters.extend([value, value, value])
    if category.strip():
        conditions.append("LOWER(category) = LOWER(?)")
        parameters.append(category.strip())
    if min_price is not None:
        conditions.append("price >= ?")
        parameters.append(min_price)
    if max_price is not None:
        conditions.append("price <= ?")
        parameters.append(max_price)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    order_clause = {
        "price_asc": "price ASC, id ASC",
        "price_desc": "price DESC, id ASC",
        "name": "name ASC, id ASC",
    }.get(sort, "id ASC")
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) AS count FROM destinations {where}", parameters).fetchone()["count"]
    newest = db.execute("SELECT COALESCE(MAX(last_synced_at), '') AS newest FROM destinations").fetchone()["newest"]
    etag = hashlib.sha256(
        f"{q.strip()}|{category.strip()}|{min_price}|{max_price}|{sort}|{limit}|{page}|{total}|{newest}".encode("utf-8")
    ).hexdigest()
    quoted_etag = f'"{etag}"'
    response.headers["ETag"] = quoted_etag
    if request.headers.get("if-none-match", "").strip() == quoted_etag:
        return Response(status_code=304, headers={"ETag": quoted_etag})
    rows = db.execute(
        f"SELECT * FROM destinations {where} ORDER BY {order_clause} LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page"] = str(page)
    response.headers["X-Per-Page"] = str(limit)
    response.headers["X-Total-Pages"] = str(pages)
    pagination_links = []
    if page > 1:
        pagination_links.append(f'<{request.url.include_query_params(page=page - 1)}>; rel="prev"')
    if page < pages:
        pagination_links.append(f'<{request.url.include_query_params(page=page + 1)}>; rel="next"')
    if pagination_links:
        response.headers["Link"] = ", ".join(pagination_links)
    return DestinationPage(
        items=[DestinationOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.get("/destinations/{slug}", response_model=DestinationDetailOut, summary="Get a destination")
def get_destination_v2(slug: str, request: Request, response: Response):
    db = get_db()
    destination = db.execute("SELECT * FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Destination not found")
    summary = db.execute(
        "SELECT COUNT(*) AS count, COALESCE(ROUND(AVG(rating), 1), 0) AS average FROM destination_reviews WHERE destination_id = ? AND approved = 1",
        (destination["id"],),
    ).fetchone()
    etag = hashlib.sha256(
        f"{destination['id']}:{destination['last_synced_at']}:{summary['count']}:{summary['average']}".encode("utf-8")
    ).hexdigest()
    quoted_etag = f'"{etag}"'
    response.headers["ETag"] = quoted_etag
    if request.headers.get("if-none-match", "").strip() == quoted_etag:
        return Response(status_code=304, headers={"ETag": quoted_etag})
    payload = dict(destination)
    payload["reviews"] = ReviewSummary(count=summary["count"], average=summary["average"])
    return DestinationDetailOut.model_validate(payload)


@router.get("/destinations/{slug}/weather", response_model=WeatherOut, summary="Get a destination forecast")
def get_destination_weather_v2(request: Request, slug: str):
    destination = get_db().execute("SELECT * FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    payload = WeatherService(
        enabled=request.app.config.get("WEATHER_PROVIDER_ENABLED", True),
        timeout=request.app.config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
        cache_ttl=request.app.config.get("PROVIDER_CACHE_TTL_SECONDS", 1800),
    ).get_forecast(destination)
    if payload is None:
        close_db()
        raise HTTPException(status_code=503, detail="Weather provider unavailable")
    return WeatherOut.model_validate(payload)


@router.get("/destinations/{slug}/attractions", response_model=AttractionsOut, summary="List nearby attractions")
def get_destination_attractions_v2(request: Request, slug: str):
    destination = get_db().execute("SELECT * FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    payload = AttractionsService(
        api_key=request.app.config.get("OPENTRIPMAP_API_KEY"),
        base_url=request.app.config.get("OPENTRIPMAP_BASE_URL"),
        timeout=request.app.config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
        cache_ttl=request.app.config.get("PROVIDER_CACHE_TTL_SECONDS", 1800),
    ).get_attractions(destination)
    return AttractionsOut.model_validate(payload)


@router.get("/destinations/{slug}/news", response_model=DestinationNewsOut, summary="Get recent destination news and safety signals")
def get_destination_news_v2(request: Request, slug: str):
    destination = get_db().execute("SELECT * FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    payload = NewsService(
        enabled=request.app.config.get("NEWS_PROVIDER_ENABLED", True),
        base_url=request.app.config.get("NEWS_PROVIDER_BASE_URL"),
        timeout=request.app.config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
        cache_ttl=request.app.config.get("PROVIDER_CACHE_TTL_SECONDS", 1800),
        timespan_days=request.app.config.get("NEWS_PROVIDER_TIMESPAN_DAYS", 7),
        max_records=request.app.config.get("NEWS_PROVIDER_MAX_RECORDS", 6),
    ).get_destination_news(destination)
    return DestinationNewsOut.model_validate(payload)


@router.get("/destinations/{slug}/insights", response_model=DestinationInsightsOut, summary="Get live destination insights")
def get_destination_insights_v2(request: Request, slug: str):
    destination = get_db().execute("SELECT * FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    try:
        config = request.app.config
        weather_payload = WeatherService(
            enabled=config.get("WEATHER_PROVIDER_ENABLED", True),
            timeout=config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
            cache_ttl=config.get("PROVIDER_CACHE_TTL_SECONDS", 1800),
        ).get_forecast(destination)
        attractions_payload = AttractionsService(
            api_key=config.get("OPENTRIPMAP_API_KEY"),
            base_url=config.get("OPENTRIPMAP_BASE_URL"),
            timeout=config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
            cache_ttl=config.get("PROVIDER_CACHE_TTL_SECONDS", 1800),
        ).get_attractions(destination)
        return DestinationInsightsOut(
            destination=destination["name"],
            weather=WeatherOut.model_validate(weather_payload) if weather_payload else None,
            attractions=AttractionsOut.model_validate(attractions_payload),
        )
    finally:
        close_db()


@router.get("/places/search", response_model=PlaceSearchOut, summary="Search external places")
def search_places_v2(request: Request, q: str = Query(min_length=2, max_length=120)):
    client = GooglePlacesClient(
        api_key=request.app.config.get("GOOGLE_PLACES_API_KEY"),
        base_url=request.app.config.get("GOOGLE_PLACES_BASE_URL"),
        timeout=request.app.config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
    )
    items = client.search_text(q.strip()) if client.api_key else None
    return PlaceSearchOut(
        query=q.strip(),
        provider=client.provider_name,
        configured=bool(client.api_key),
        items=[item.__dict__ for item in items or ()],
    )


@router.get("/destination-suggestions", response_model=DestinationSuggestionsOut, summary="Suggest curated destinations")
def destination_suggestions_v2(q: str = Query(default="", max_length=120), limit: int = Query(default=8, ge=1, le=20)):
    query = q.strip()
    if query:
        like = f"%{query}%"
        rows = get_db().execute(
            "SELECT id, slug, name, state, category, price, image FROM destinations WHERE name LIKE ? OR state LIKE ? OR category LIKE ? ORDER BY name LIMIT ?",
            (like, like, like, limit),
        ).fetchall()
    else:
        rows = get_db().execute(
            "SELECT id, slug, name, state, category, price, image FROM destinations ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()
    return DestinationSuggestionsOut(query=query, items=[dict(row) for row in rows])


@router.get("/destination-categories", response_model=DestinationCategoriesOut, summary="List destination categories")
def destination_categories_v2():
    rows = get_db().execute("SELECT DISTINCT category FROM destinations WHERE category <> '' ORDER BY category").fetchall()
    return DestinationCategoriesOut(items=[row["category"] for row in rows])


@router.get("/destination-filters", response_model=DestinationFiltersOut, summary="Describe destination filters")
def destination_filters_v2():
    db = get_db()
    categories = db.execute("SELECT DISTINCT category FROM destinations WHERE category <> '' ORDER BY category").fetchall()
    prices = db.execute("SELECT COALESCE(MIN(price), 0) AS minimum, COALESCE(MAX(price), 0) AS maximum FROM destinations").fetchone()
    return DestinationFiltersOut(
        categories=[row["category"] for row in categories],
        min_price=prices["minimum"],
        max_price=prices["maximum"],
    )


@router.get("/destination-stats", response_model=DestinationStatsOut, summary="Summarize the destination catalogue")
def destination_stats_v2():
    db = get_db()
    total = db.execute("SELECT COUNT(*) AS count FROM destinations").fetchone()["count"]
    category_rows = db.execute("SELECT category, COUNT(*) AS count FROM destinations GROUP BY category ORDER BY category").fetchall()
    prices = db.execute("SELECT COALESCE(MIN(price), 0) AS minimum, COALESCE(MAX(price), 0) AS maximum FROM destinations").fetchone()
    return DestinationStatsOut(
        total=total,
        categories={row["category"]: row["count"] for row in category_rows},
        min_price=prices["minimum"],
        max_price=prices["maximum"],
    )


@router.get("/destination-recommendations", response_model=DestinationRecommendationsOut, summary="Recommend similar destinations")
def destination_recommendations_v2(
    slug: str = Query(min_length=1, max_length=80),
    limit: int = Query(default=3, ge=1, le=8),
):
    db = get_db()
    destination = db.execute("SELECT id, name, category, price FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    rows = db.execute(
        """
        SELECT slug, name, state, category, price, duration, image,
               CASE WHEN category = ? THEN 'Similar experience' ELSE 'Close to your budget' END AS reason
        FROM destinations
        WHERE id <> ?
        ORDER BY CASE WHEN category = ? THEN 0 ELSE 1 END,
                 ABS(price - ?), name
        LIMIT ?
        """,
        (destination["category"], destination["id"], destination["category"], destination["price"], limit),
    ).fetchall()
    return DestinationRecommendationsOut(
        destination=destination["name"],
        items=[DestinationRecommendationOut.model_validate(dict(row)) for row in rows],
    )


def _visitor_token(request: Request):
    return request.session.setdefault("visitor_token", secrets.token_urlsafe(24))


@router.get("/saved-trips", response_model=SavedTripPage, tags=["saved trips"], summary="List saved trips for this browser")
def list_saved_trips_v2(request: Request):
    token = _visitor_token(request)
    rows = get_db().execute(
        """
        SELECT s.id, d.id AS destination_id, d.slug, d.name, d.state, d.category,
               d.price, d.duration, d.image, s.created_at
        FROM saved_trips s
        JOIN destinations d ON d.id = s.destination_id
        WHERE s.visitor_token = ?
        ORDER BY s.created_at DESC, s.id DESC
        """,
        (token,),
    ).fetchall()
    return SavedTripPage(items=[SavedTripOut.model_validate(dict(row)) for row in rows], total=len(rows))


@router.post("/saved-trips/{destination_id}", response_model=SavedTripActionOut, status_code=201, tags=["saved trips"], summary="Save a destination")
def save_trip_v2(request: Request, destination_id: int):
    db = get_db()
    if db.execute("SELECT 1 FROM destinations WHERE id = ?", (destination_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    db.execute(
        "INSERT OR IGNORE INTO saved_trips (visitor_token, destination_id) VALUES (?, ?)",
        (_visitor_token(request), destination_id),
    )
    db.commit()
    return SavedTripActionOut(destination_id=destination_id, saved=True)


@router.delete("/saved-trips/{destination_id}", response_model=SavedTripActionOut, tags=["saved trips"], summary="Remove a saved destination")
def remove_saved_trip_v2(request: Request, destination_id: int):
    db = get_db()
    db.execute(
        "DELETE FROM saved_trips WHERE visitor_token = ? AND destination_id = ?",
        (_visitor_token(request), destination_id),
    )
    db.commit()
    return SavedTripActionOut(destination_id=destination_id, saved=False)


@router.get("/destination-search", response_model=DestinationSearchOut, summary="Search curated and external destinations")
def destination_search_v2(
    request: Request,
    q: str = Query(min_length=2, max_length=120),
    limit: int = Query(default=8, ge=1, le=20),
):
    query = q.strip()
    local = destination_suggestions_v2(query, limit)
    client = GooglePlacesClient(
        api_key=request.app.config.get("GOOGLE_PLACES_API_KEY"),
        base_url=request.app.config.get("GOOGLE_PLACES_BASE_URL"),
        timeout=request.app.config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
    )
    external = client.search_text(query, page_size=min(limit, 10)) if client.api_key else ()
    return DestinationSearchOut(
        query=query,
        local=local.items,
        external=[item.__dict__ for item in external or ()],
        external_configured=bool(client.api_key),
    )


@router.get("/news/search", response_model=DestinationNewsOut, tags=["system"], summary="Search recent news for a place")
def search_destination_news_v2(request: Request, q: str = Query(min_length=2, max_length=120)):
    payload = NewsService(
        enabled=request.app.config.get("NEWS_PROVIDER_ENABLED", True),
        base_url=request.app.config.get("NEWS_PROVIDER_BASE_URL"),
        timeout=request.app.config.get("PROVIDER_HTTP_TIMEOUT_SECONDS", 5.0),
        cache_ttl=request.app.config.get("PROVIDER_CACHE_TTL_SECONDS", 1800),
        timespan_days=request.app.config.get("NEWS_PROVIDER_TIMESPAN_DAYS", 7),
        max_records=request.app.config.get("NEWS_PROVIDER_MAX_RECORDS", 6),
    ).search(q.strip())
    return DestinationNewsOut.model_validate(payload)


@router.post("/destinations/{slug}/reviews", response_model=ReviewOut, status_code=201, tags=["reviews"], summary="Create a destination review")
def create_review_v2(slug: str, payload: ReviewCreateIn):
    destination = get_db().execute("SELECT id FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    db = get_db()
    cursor = db.execute(
        "INSERT INTO destination_reviews (destination_id, full_name, rating, comment) VALUES (?, ?, ?, ?)",
        (destination["id"], payload.full_name.strip(), payload.rating, payload.comment.strip()),
    )
    db.commit()
    row = db.execute("SELECT id, full_name, rating, comment, created_at FROM destination_reviews WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return ReviewOut(
        id=row["id"],
        full_name=row["full_name"],
        rating=row["rating"],
        comment=row["comment"],
        created_at=row["created_at"],
        helpful_count=0,
    )


@router.post("/reviews/{review_id}/helpful", response_model=ReviewHelpfulOut, tags=["reviews"], summary="Mark a review helpful")
def mark_review_helpful_v2(request: Request, review_id: int):
    db = get_db()
    review = db.execute("SELECT id FROM destination_reviews WHERE id = ? AND approved = 1", (review_id,)).fetchone()
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    voter_token = request.session.setdefault("review_voter_token", secrets.token_urlsafe(16))
    db.execute("INSERT OR IGNORE INTO review_votes (review_id, voter_token) VALUES (?, ?)", (review_id, voter_token))
    db.commit()
    count = db.execute("SELECT COUNT(*) AS count FROM review_votes WHERE review_id = ?", (review_id,)).fetchone()["count"]
    return ReviewHelpfulOut(review_id=review_id, helpful_count=count)


@router.post("/reviews/{review_id}/report", response_model=ReviewReportOut, status_code=201, tags=["reviews"], summary="Report a review")
def report_review_v2(request: Request, review_id: int, payload: ReviewReportIn):
    db = get_db()
    review = db.execute("SELECT id FROM destination_reviews WHERE id = ? AND approved = 1", (review_id,)).fetchone()
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    reporter_token = request.session.setdefault("reporter_token", secrets.token_urlsafe(24))
    cursor = db.execute(
        "INSERT OR IGNORE INTO review_reports (review_id, reporter_token, reason) VALUES (?, ?, ?)",
        (review_id, reporter_token, payload.reason.strip()),
    )
    db.commit()
    return ReviewReportOut(review_id=review_id, status="reported", created=bool(cursor.rowcount))


@router.get("/destinations/{slug}/reviews", response_model=ReviewPage, tags=["reviews"], summary="List approved destination reviews")
def list_reviews_v2(
    slug: str,
    response: Response,
    limit: int = Query(default=20, ge=1, le=50),
    page: int = Query(default=1, ge=1),
):
    destination = get_db().execute("SELECT id FROM destinations WHERE slug = ?", (slug,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    total = get_db().execute(
        "SELECT COUNT(*) AS count FROM destination_reviews WHERE destination_id = ? AND approved = 1",
        (destination["id"],),
    ).fetchone()["count"]
    rows = get_db().execute(
        "SELECT r.id, r.full_name, r.rating, r.comment, r.created_at, (SELECT COUNT(*) FROM review_votes v WHERE v.review_id = r.id) AS helpful_count FROM destination_reviews r WHERE r.destination_id = ? AND r.approved = 1 ORDER BY r.created_at DESC, r.id DESC LIMIT ? OFFSET ?",
        (destination["id"], limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page"] = str(page)
    response.headers["X-Per-Page"] = str(limit)
    response.headers["X-Total-Pages"] = str(pages)
    return ReviewPage(
        items=[ReviewOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.get("/booking-rules", response_model=BookingRulesOut, tags=["booking"], summary="Get booking constraints")
def booking_rules_v2():
    return BookingRulesOut(
        min_departure=date.today().isoformat(),
        max_departure=(date.today() + timedelta(days=365)).isoformat(),
        max_travelers=20,
    )


@router.get("/booking-quote", response_model=BookingQuoteOut, tags=["booking"], summary="Calculate a booking estimate")
def booking_quote_v2(
    destination_id: int = Query(ge=1),
    travelers: int = Query(default=1, ge=1, le=20),
):
    destination = get_db().execute(
        "SELECT id, name, price FROM destinations WHERE id = ?",
        (destination_id,),
    ).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    return BookingQuoteOut(
        destination_id=destination["id"],
        destination=destination["name"],
        travelers=travelers,
        unit_price=destination["price"],
        total=destination["price"] * travelers,
    )


@router.get("/availability", response_model=AvailabilityOut, tags=["booking"], summary="Check destination availability")
def get_availability_v2(destination_id: int = Query(ge=1), departure_date: date = Query()):
    destination = get_db().execute(
        "SELECT id, name FROM destinations WHERE id = ?",
        (destination_id,),
    ).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    row = get_db().execute(
        "SELECT capacity, reserved_travelers FROM booking_availability WHERE destination_id = ? AND departure_date = ?",
        (destination_id, departure_date.isoformat()),
    ).fetchone()
    if row is None:
        return AvailabilityOut(
            destination_id=destination_id,
            destination=destination["name"],
            departure_date=departure_date.isoformat(),
            reserved_travelers=0,
            status="unlimited",
        )
    available = max(0, row["capacity"] - row["reserved_travelers"])
    return AvailabilityOut(
        destination_id=destination_id,
        destination=destination["name"],
        departure_date=departure_date.isoformat(),
        capacity=row["capacity"],
        reserved_travelers=row["reserved_travelers"],
        available_travelers=available,
        status="available" if available else "full",
    )


@router.put(
    "/admin/availability",
    response_model=AvailabilityOut,
    tags=["admin"],
    summary="Set destination capacity for a departure date",
    dependencies=[Depends(require_admin_v2)],
)
def set_availability_v2(payload: AvailabilitySetIn):
    if payload.departure_date < date.today():
        raise HTTPException(status_code=422, detail="Availability cannot be set in the past")
    db = get_db()
    destination = db.execute("SELECT id, name FROM destinations WHERE id = ?", (payload.destination_id,)).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    departure_date = payload.departure_date.isoformat()
    usage = db.execute(
        """
        SELECT COALESCE(SUM(travelers), 0) AS reserved
        FROM bookings
        WHERE destination_id = ? AND departure_date = ? AND status IN ('pending', 'confirmed')
        """,
        (payload.destination_id, departure_date),
    ).fetchone()["reserved"]
    if payload.capacity < usage:
        raise HTTPException(status_code=409, detail=f"Capacity is below the {usage} travellers already reserved")
    db.execute(
        """
        INSERT INTO booking_availability (destination_id, departure_date, capacity, reserved_travelers)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(destination_id, departure_date) DO UPDATE SET
            capacity = excluded.capacity,
            reserved_travelers = excluded.reserved_travelers,
            updated_at = CURRENT_TIMESTAMP
        """,
        (payload.destination_id, departure_date, payload.capacity, usage),
    )
    _write_admin_audit("availability.updated", "booking_availability", payload.destination_id, {"departure_date": departure_date, "capacity": payload.capacity})
    db.commit()
    available = payload.capacity - usage
    return AvailabilityOut(
        destination_id=payload.destination_id,
        destination=destination["name"],
        departure_date=departure_date,
        capacity=payload.capacity,
        reserved_travelers=usage,
        available_travelers=available,
        status="available" if available else "full",
    )


@router.post("/booking-lookup", response_model=BookingLookupOut, tags=["booking"], summary="Look up a booking request")
def booking_lookup_v2(payload: BookingLookupIn):
    try:
        booking_id = int(payload.reference.removeprefix("TRV-"))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Booking not found") from exc
    row = get_db().execute(
        """
        SELECT b.id, d.name AS destination, b.status, b.departure_date,
               b.travelers, b.quoted_amount
        FROM bookings b
        JOIN destinations d ON d.id = b.destination_id
        WHERE b.id = ? AND LOWER(b.email) = ?
        """,
        (booking_id, payload.email),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return BookingLookupOut(reference=f"TRV-{row['id']:05d}", **dict(row))


@router.post("/bookings", response_model=BookingOut, status_code=201, tags=["booking"], summary="Create a booking request")
def create_booking_v2(
    request: Request,
    payload: BookingCreateIn,
    response: Response,
    idempotency_key: str = Header(default="", alias="Idempotency-Key", max_length=120),
):
    if not allow_public_form(
        request.app.config,
        payload.website,
        payload.turnstile_token,
        request.client.host if request.client else "",
    ):
        raise HTTPException(status_code=400, detail="Human verification failed")
    db = get_db()
    idempotency_key = idempotency_key.strip() or None
    if idempotency_key:
        existing = db.execute("SELECT * FROM bookings WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if existing is not None:
            response.status_code = 200
            existing_payload = dict(existing)
            existing_payload["payment_token"] = booking_payment_token(
                request.app.config["SECRET_KEY"], existing["id"], existing["email"]
            )
            return BookingOut.model_validate(existing_payload)
    if payload.departure_date < date.today():
        raise HTTPException(status_code=422, detail="Departure date cannot be in the past")
    destination = db.execute(
        "SELECT id, price FROM destinations WHERE id = ?",
        (payload.destination_id,),
    ).fetchone()
    if destination is None:
        raise HTTPException(status_code=404, detail="Destination not found")
    departure_date = payload.departure_date.isoformat()
    if db.execute(
        "SELECT 1 FROM bookings WHERE destination_id = ? AND email = ? AND departure_date = ? AND status = 'pending' LIMIT 1",
        (payload.destination_id, payload.email, departure_date),
    ).fetchone():
        raise HTTPException(status_code=409, detail="A similar pending request already exists for this destination and date")
    if not reserve_booking_capacity(payload.destination_id, departure_date, payload.travelers):
        raise HTTPException(status_code=409, detail="This destination is full for the selected departure date")
    cursor = db.execute(
        "INSERT INTO bookings (destination_id, full_name, email, phone, travelers, departure_date, notes, quoted_amount, idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            payload.destination_id,
            payload.full_name.strip(),
            payload.email,
            payload.phone,
            payload.travelers,
            departure_date,
            payload.notes.strip(),
            destination["price"] * payload.travelers,
            idempotency_key,
        ),
    )
    db.commit()
    row = db.execute(
        "SELECT b.*, d.name AS destination_name FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    notify_booking_created(request.app.config, row)
    booking_payload = dict(row)
    booking_payload["payment_token"] = booking_payment_token(
        request.app.config["SECRET_KEY"], row["id"], row["email"]
    )
    return BookingOut.model_validate(booking_payload)


def _payment_booking(request, booking_id, token):
    booking = get_db().execute(
        """
        SELECT b.*, d.name AS destination_name
        FROM bookings b
        JOIN destinations d ON d.id = b.destination_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()
    expected = booking_payment_token(request.app.config["SECRET_KEY"], booking_id, booking["email"]) if booking else ""
    if booking is None or not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def _payment_status(row):
    return PaymentStatusOut(
        booking_id=row["booking_id"],
        reference=f"TRV-{row['booking_id']:05d}",
        order_id=row["provider_order_id"],
        payment_id=row["provider_payment_id"],
        amount=row["amount"],
        currency=row["currency"],
        status=row["status"],
    )


@router.post(
    "/bookings/{booking_id}/payment-order",
    response_model=PaymentOrderOut,
    tags=["booking"],
    summary="Create a Razorpay order for a booking",
)
def create_payment_order_v2(request: Request, booking_id: int, payload: PaymentAccessIn):
    booking = _payment_booking(request, booking_id, payload.token)
    service = RazorpayService.from_config(request.app.config)
    if not service.configured:
        raise HTTPException(status_code=503, detail="Razorpay payments are not configured")
    if booking["status"] in {"cancelled", "completed"}:
        raise HTTPException(status_code=409, detail="This booking cannot accept a payment")
    if booking["quoted_amount"] <= 0:
        raise HTTPException(status_code=409, detail="This booking does not have a payable quote")
    db = get_db()
    latest = db.execute(
        """
        SELECT * FROM payment_orders
        WHERE booking_id = ? AND provider = 'razorpay'
        ORDER BY id DESC LIMIT 1
        """,
        (booking_id,),
    ).fetchone()
    if latest is not None and latest["status"] == "paid":
        raise HTTPException(status_code=409, detail="This booking has already been paid")
    if latest is not None and latest["status"] == "created" and latest["provider_order_id"]:
        return PaymentOrderOut(
            booking_id=booking_id,
            reference=f"TRV-{booking_id:05d}",
            key_id=service.key_id,
            order_id=latest["provider_order_id"],
            amount=latest["amount"],
            currency=latest["currency"],
            status=latest["status"],
        )

    amount = payment_amount_in_subunits(booking["quoted_amount"])
    currency = str(request.app.config.get("RAZORPAY_CURRENCY", "INR")).upper()
    receipt = f"TRV-{booking_id:05d}-{secrets.token_hex(4)}"
    cursor = db.execute(
        """
        INSERT INTO payment_orders (booking_id, provider, receipt, amount, currency, status)
        VALUES (?, 'razorpay', ?, ?, ?, 'creating')
        """,
        (booking_id, receipt, amount, currency),
    )
    payment_row_id = cursor.lastrowid
    db.commit()
    try:
        order = service.create_order(
            amount=amount,
            currency=currency,
            receipt=receipt,
            notes={"booking_reference": f"TRV-{booking_id:05d}"},
        )
    except RazorpayError as exc:
        db.execute(
            "UPDATE payment_orders SET status = 'failed', failure_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (str(exc)[:500], payment_row_id),
        )
        db.commit()
        raise HTTPException(status_code=502, detail="Razorpay could not create a payment order") from exc
    if int(order.get("amount", amount)) != amount or str(order.get("currency", currency)).upper() != currency:
        db.execute(
            "UPDATE payment_orders SET status = 'failed', failure_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            ("Razorpay returned an unexpected amount or currency", payment_row_id),
        )
        db.commit()
        raise HTTPException(status_code=502, detail="Razorpay returned an invalid payment order")
    db.execute(
        "UPDATE payment_orders SET provider_order_id = ?, status = 'created', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (order["id"], payment_row_id),
    )
    db.commit()
    return PaymentOrderOut(
        booking_id=booking_id,
        reference=f"TRV-{booking_id:05d}",
        key_id=service.key_id,
        order_id=order["id"],
        amount=amount,
        currency=currency,
        status="created",
    )


@router.post(
    "/bookings/{booking_id}/payment/verify",
    response_model=PaymentStatusOut,
    tags=["booking"],
    summary="Verify a Razorpay payment signature",
)
def verify_payment_v2(request: Request, booking_id: int, payload: PaymentVerifyIn):
    _payment_booking(request, booking_id, payload.token)
    payment = get_db().execute(
        "SELECT * FROM payment_orders WHERE booking_id = ? AND provider = 'razorpay' AND provider_order_id = ?",
        (booking_id, payload.razorpay_order_id),
    ).fetchone()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment order not found")
    if payment["status"] == "paid":
        if payment["provider_payment_id"] != payload.razorpay_payment_id:
            raise HTTPException(status_code=409, detail="Payment order is already linked to another payment")
        return _payment_status(payment)
    service = RazorpayService.from_config(request.app.config)
    if not service.configured:
        raise HTTPException(status_code=503, detail="Razorpay payments are not configured")
    if not service.verify_signature(
        order_id=payload.razorpay_order_id,
        payment_id=payload.razorpay_payment_id,
        signature=payload.razorpay_signature,
        key_secret=service.key_secret,
    ):
        raise HTTPException(status_code=400, detail="Payment signature verification failed")
    db = get_db()
    db.execute(
        """
        UPDATE payment_orders
        SET provider_payment_id = ?, status = 'paid', paid_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (payload.razorpay_payment_id, payment["id"]),
    )
    _write_admin_audit("payment.paid", "payment_order", payment["id"], {"booking_id": booking_id, "provider": "razorpay"})
    db.commit()
    updated = db.execute("SELECT * FROM payment_orders WHERE id = ?", (payment["id"],)).fetchone()
    return _payment_status(updated)


@router.post(
    "/bookings/{booking_id}/payment/failure",
    response_model=PaymentStatusOut,
    tags=["booking"],
    summary="Record an incomplete Razorpay checkout",
)
def record_payment_failure_v2(request: Request, booking_id: int, payload: PaymentFailureIn):
    _payment_booking(request, booking_id, payload.token)
    payment = get_db().execute(
        "SELECT * FROM payment_orders WHERE booking_id = ? AND provider = 'razorpay' AND provider_order_id = ?",
        (booking_id, payload.razorpay_order_id),
    ).fetchone()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment order not found")
    if payment["status"] == "paid":
        return _payment_status(payment)
    db = get_db()
    db.execute(
        "UPDATE payment_orders SET status = 'failed', failure_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (payload.reason.strip()[:500] or "payment_not_completed", payment["id"]),
    )
    db.commit()
    updated = db.execute("SELECT * FROM payment_orders WHERE id = ?", (payment["id"],)).fetchone()
    return _payment_status(updated)


def _apply_payment_webhook(db, event_type, payload):
    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    order_entity = payload.get("payload", {}).get("order", {}).get("entity", {})
    payment_id = payment_entity.get("id")
    order_id = payment_entity.get("order_id") or order_entity.get("id")
    payment = None
    if order_id:
        payment = db.execute(
            "SELECT * FROM payment_orders WHERE provider = 'razorpay' AND provider_order_id = ?",
            (order_id,),
        ).fetchone()
    if payment is None and payment_id:
        payment = db.execute(
            "SELECT * FROM payment_orders WHERE provider = 'razorpay' AND provider_payment_id = ?",
            (payment_id,),
        ).fetchone()
    if event_type in {"payment.authorized", "payment.captured", "order.paid"} and payment is not None:
        db.execute(
            """
            UPDATE payment_orders
            SET provider_payment_id = COALESCE(provider_payment_id, ?),
                status = 'paid',
                captured_at = COALESCE(captured_at, CURRENT_TIMESTAMP),
                paid_at = COALESCE(paid_at, CURRENT_TIMESTAMP),
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (payment_id, payment["id"]),
        )
    elif event_type == "payment.failed" and payment is not None:
        db.execute(
            "UPDATE payment_orders SET status = 'failed', failure_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (str(payment_entity.get("error_description") or "payment_failed")[:500], payment["id"]),
        )
    elif event_type.startswith("refund."):
        refund_entity = payload.get("payload", {}).get("refund", {}).get("entity", {})
        refund_id = refund_entity.get("id")
        refund_payment_id = refund_entity.get("payment_id")
        if refund_id and refund_payment_id and payment is None:
            payment = db.execute(
                "SELECT * FROM payment_orders WHERE provider = 'razorpay' AND provider_payment_id = ?",
                (refund_payment_id,),
            ).fetchone()
        if refund_id and payment is not None:
            status = str(refund_entity.get("status") or event_type.removeprefix("refund."))
            refund_status = "failed" if status == "failed" else status
            db.execute(
                """
                INSERT OR IGNORE INTO payment_refunds
                    (payment_order_id, provider_refund_id, receipt, amount, currency, status, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payment["id"],
                    refund_id,
                    f"webhook-{refund_id}",
                    int(refund_entity.get("amount") or 0),
                    str(refund_entity.get("currency") or payment["currency"]),
                    refund_status,
                    "Razorpay webhook update",
                ),
            )
            db.execute(
                "UPDATE payment_refunds SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE provider_refund_id = ?",
                (refund_status, refund_id),
            )
            active_refunds = db.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS amount
                FROM payment_refunds
                WHERE payment_order_id = ? AND status NOT IN ('failed', 'rejected')
                """,
                (payment["id"],),
            ).fetchone()["amount"]
            payment_status = "refunded" if active_refunds >= payment["amount"] else "partially_refunded"
            db.execute(
                "UPDATE payment_orders SET refunded_amount = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (active_refunds, payment_status, payment["id"]),
            )


@router.post(
    "/payments/razorpay/webhook",
    response_model=PaymentWebhookOut,
    tags=["booking"],
    summary="Process a signed Razorpay webhook",
)
async def razorpay_webhook_v2(request: Request):
    if not request.app.config.get("RAZORPAY_WEBHOOK_ENABLED") or not request.app.config.get("RAZORPAY_WEBHOOK_SECRET"):
        raise HTTPException(status_code=503, detail="Razorpay webhooks are not configured")
    raw_body = await request.body()
    signature = request.headers.get("x-razorpay-signature", "")
    service = RazorpayService.from_config(request.app.config)
    if not service.verify_webhook_signature(
        raw_body=raw_body,
        signature=signature,
        webhook_secret=request.app.config["RAZORPAY_WEBHOOK_SECRET"],
    ):
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook payload") from exc
    event_type = str(payload.get("event") or "unknown")
    event_id = request.headers.get("x-razorpay-event-id", "").strip() or str(payload.get("id") or "").strip()
    if not event_id:
        raise HTTPException(status_code=400, detail="Razorpay webhook event ID is required")
    db = get_db()
    cursor = db.execute(
        "INSERT OR IGNORE INTO payment_webhook_events (event_id, event_type, payload) VALUES (?, ?, ?)",
        (event_id, event_type, raw_body.decode("utf-8")),
    )
    if not cursor.rowcount:
        db.commit()
        return PaymentWebhookOut(status="duplicate")
    _apply_payment_webhook(db, event_type, payload)
    db.commit()
    return PaymentWebhookOut(status="processed")


@router.post(
    "/admin/payment-orders/{payment_order_id}/refund",
    response_model=PaymentRefundOut,
    tags=["admin"],
    summary="Create a Razorpay refund",
    dependencies=[Depends(require_admin_v2)],
)
def create_payment_refund_v2(request: Request, payment_order_id: int, payload: PaymentRefundIn):
    db = get_db()
    payment = db.execute(
        "SELECT * FROM payment_orders WHERE id = ? AND provider = 'razorpay'",
        (payment_order_id,),
    ).fetchone()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment order not found")
    if payment["status"] not in {"paid", "partially_refunded"}:
        raise HTTPException(status_code=409, detail="Only paid payments can be refunded")
    remaining = payment["amount"] - payment["refunded_amount"]
    amount = payment_amount_in_subunits(payload.amount) if payload.amount is not None else remaining
    if amount <= 0 or amount > remaining:
        raise HTTPException(status_code=409, detail="Refund amount exceeds the remaining captured payment")
    service = RazorpayService.from_config(request.app.config)
    if not service.configured:
        raise HTTPException(status_code=503, detail="Razorpay payments are not configured")
    receipt = f"TRV-{payment['booking_id']:05d}-R{payment_order_id}-{secrets.token_hex(3)}"
    cursor = db.execute(
        """
        INSERT INTO payment_refunds (payment_order_id, receipt, amount, currency, status, reason)
        VALUES (?, ?, ?, ?, 'creating', ?)
        """,
        (payment_order_id, receipt, amount, payment["currency"], payload.reason.strip()[:500]),
    )
    refund_row_id = cursor.lastrowid
    db.commit()
    try:
        refund = service.create_refund(
            payment_id=payment["provider_payment_id"],
            amount=amount,
            receipt=receipt,
            notes={"booking_reference": f"TRV-{payment['booking_id']:05d}"},
            request_id=receipt,
        )
    except RazorpayError as exc:
        db.execute(
            "UPDATE payment_refunds SET status = 'failed', reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (str(exc)[:500], refund_row_id),
        )
        db.commit()
        raise HTTPException(status_code=502, detail="Razorpay could not create the refund") from exc
    refund_status = str(refund.get("status") or "created")
    new_refunded_amount = payment["refunded_amount"] + amount
    payment_status = "refunded" if new_refunded_amount >= payment["amount"] else "partially_refunded"
    db.execute(
        "UPDATE payment_refunds SET provider_refund_id = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (refund["id"], refund_status, refund_row_id),
    )
    db.execute(
        "UPDATE payment_orders SET refunded_amount = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (new_refunded_amount, payment_status, payment_order_id),
    )
    _write_admin_audit("payment.refund_requested", "payment_order", payment_order_id, {"amount": amount, "refund_id": refund["id"]})
    db.commit()
    result = db.execute("SELECT * FROM payment_refunds WHERE id = ?", (refund_row_id,)).fetchone()
    return PaymentRefundOut.model_validate(dict(result))


@router.get(
    "/admin/payments",
    response_model=AdminPaymentPage,
    tags=["admin"],
    summary="List payment orders for reconciliation",
    dependencies=[Depends(require_admin_v2)],
)
def list_admin_payments_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=40),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = ["p.provider = 'razorpay'"]
    parameters = []
    if q.strip():
        conditions.append("(b.email LIKE ? OR b.full_name LIKE ? OR CAST(p.id AS TEXT) = ? OR p.provider_payment_id = ?)")
        value = f"%{q.strip()}%"
        parameters.extend([value, value, q.strip(), q.strip()])
    if status.strip():
        conditions.append("p.status = ?")
        parameters.append(status.strip())
    where = f"WHERE {' AND '.join(conditions)}"
    db = get_db()
    total = db.execute(
        f"SELECT COUNT(*) AS count FROM payment_orders p JOIN bookings b ON b.id = p.booking_id JOIN destinations d ON d.id = b.destination_id {where}",
        parameters,
    ).fetchone()["count"]
    rows = db.execute(
        f"""
        SELECT p.*, b.full_name, b.email, d.name AS destination_name
        FROM payment_orders p
        JOIN bookings b ON b.id = p.booking_id
        JOIN destinations d ON d.id = b.destination_id
        {where}
        ORDER BY p.created_at DESC, p.id DESC
        LIMIT ? OFFSET ?
        """,
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return AdminPaymentPage(
        items=[AdminPaymentOut(reference=f"TRV-{row['booking_id']:05d}", **dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.post("/contact", response_model=ContactOut, status_code=201, tags=["contact"], summary="Create a contact message")
def create_contact_v2(
    request: Request,
    payload: ContactIn,
    response: Response,
    idempotency_key: str = Header(default="", alias="Idempotency-Key", max_length=120),
):
    if not allow_public_form(
        request.app.config,
        payload.website,
        payload.turnstile_token,
        request.client.host if request.client else "",
    ):
        raise HTTPException(status_code=400, detail="Human verification failed")
    db = get_db()
    idempotency_key = idempotency_key.strip() or None
    if idempotency_key:
        existing = db.execute("SELECT id FROM contact_messages WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if existing is not None:
            response.status_code = 200
            return ContactOut(id=existing["id"], status="received")
    cursor = db.execute(
        "INSERT INTO contact_messages (full_name, email, subject, message, idempotency_key) VALUES (?, ?, ?, ?, ?)",
        (payload.full_name.strip(), payload.email, payload.subject.strip() or "General enquiry", payload.message.strip(), idempotency_key),
    )
    db.commit()
    contact_message = db.execute("SELECT * FROM contact_messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
    notify_contact_received(request.app.config, contact_message)
    return ContactOut(id=cursor.lastrowid, status="received")


@router.post("/newsletter/unsubscribe", response_model=ActionOut, tags=["newsletter"], summary="Unsubscribe from travel notes")
def unsubscribe_newsletter_v2(payload: NewsletterActionIn):
    cursor = get_db().execute("UPDATE newsletter_subscribers SET active = 0 WHERE email = ?", (payload.email,))
    get_db().commit()
    return ActionOut(status="unsubscribed" if cursor.rowcount else "not_found")


@router.post("/newsletter/subscribe", response_model=ActionOut, tags=["newsletter"], summary="Subscribe to travel notes")
def subscribe_newsletter_v2(payload: NewsletterActionIn):
    db = get_db()
    existing = db.execute("SELECT active FROM newsletter_subscribers WHERE email = ?", (payload.email,)).fetchone()
    if existing is None:
        db.execute("INSERT INTO newsletter_subscribers (email) VALUES (?)", (payload.email,))
        status = "subscribed"
    elif existing["active"]:
        status = "already_subscribed"
    else:
        db.execute("UPDATE newsletter_subscribers SET active = 1 WHERE email = ?", (payload.email,))
        status = "subscribed"
    db.commit()
    return ActionOut(status=status)


@router.post("/bookings/{booking_id}/cancellation", response_model=CancellationOut, status_code=201, tags=["booking"], summary="Request a booking cancellation")
def request_cancellation_v2(booking_id: int, payload: CancellationIn):
    db = get_db()
    booking = db.execute("SELECT id, email, status FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if payload.email != booking["email"] or booking["status"] in {"cancelled", "completed"}:
        raise HTTPException(status_code=409, detail="Booking cannot be cancelled with the supplied details")
    if db.execute("SELECT 1 FROM booking_cancellations WHERE booking_id = ? AND status = 'requested'", (booking_id,)).fetchone():
        raise HTTPException(status_code=409, detail="A cancellation request is already open")
    cursor = db.execute("INSERT INTO booking_cancellations (booking_id, reason) VALUES (?, ?)", (booking_id, payload.reason.strip()))
    db.commit()
    return CancellationOut(id=cursor.lastrowid, status="requested")


@router.get(
    "/admin/bookings/{booking_id}",
    response_model=BookingOut,
    tags=["admin"],
    summary="Get a booking request",
    dependencies=[Depends(require_admin_v2)],
)
def get_booking_v2(booking_id: int):
    booking = get_db().execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return BookingOut.model_validate(dict(booking))


@router.post(
    "/admin/bookings/{booking_id}/status",
    response_model=BookingStatusOut,
    tags=["admin"],
    summary="Update booking status",
    dependencies=[Depends(require_admin_v2)],
)
def update_booking_status_v2(request: Request, booking_id: int, payload: BookingStatusIn):
    transitions = {
        "pending": {"pending", "confirmed", "cancelled"},
        "confirmed": {"confirmed", "completed", "cancelled"},
        "cancelled": {"cancelled"},
        "completed": {"completed"},
    }
    db = get_db()
    booking = db.execute("SELECT id, status, destination_id, departure_date, travelers FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if payload.status not in transitions.get(booking["status"], set()):
        raise HTTPException(status_code=409, detail=f"Cannot move booking from {booking['status']} to {payload.status}")
    db.execute("UPDATE bookings SET status = ? WHERE id = ?", (payload.status, booking_id))
    if payload.status in {"cancelled", "completed"} and booking["status"] in {"pending", "confirmed"}:
        release_booking_capacity(booking["destination_id"], booking["departure_date"], booking["travelers"])
    _write_admin_audit("booking.status_changed", "booking", booking_id, {"from": booking["status"], "to": payload.status})
    db.commit()
    updated_booking = db.execute(
        "SELECT b.*, d.name AS destination_name FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    notify_booking_status_changed(request.app.config, updated_booking, booking["status"])
    return BookingStatusOut(id=booking_id, status=payload.status)


@router.get(
    "/admin/bookings",
    response_model=AdminBookingPage,
    tags=["admin"],
    summary="List booking requests",
    dependencies=[Depends(require_admin_v2)],
)
def list_admin_bookings_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", pattern="^(|pending|confirmed|cancelled|completed)$"),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if q.strip():
        value = f"%{q.strip()}%"
        conditions.append("(b.full_name LIKE ? OR b.email LIKE ? OR b.phone LIKE ? OR d.name LIKE ?)")
        parameters.extend([value] * 4)
    if status:
        conditions.append("b.status = ?")
        parameters.append(status)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(
        f"SELECT COUNT(*) AS count FROM bookings b JOIN destinations d ON d.id = b.destination_id {where}",
        parameters,
    ).fetchone()["count"]
    rows = db.execute(
        f"SELECT b.*, d.name AS destination_name, d.state AS destination_state FROM bookings b JOIN destinations d ON d.id = b.destination_id {where} ORDER BY b.created_at DESC, b.id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return AdminBookingPage(
        items=[AdminBookingOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.get(
    "/admin/cancellations",
    response_model=AdminCancellationPage,
    tags=["admin"],
    summary="List booking cancellation requests",
    dependencies=[Depends(require_admin_v2)],
)
def list_admin_cancellations_v2(
    response: Response,
    status: str = Query(default="", max_length=30),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if status.strip():
        conditions.append("c.status = ?")
        parameters.append(status.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(
        f"SELECT COUNT(*) AS count FROM booking_cancellations c JOIN bookings b ON b.id = c.booking_id JOIN destinations d ON d.id = b.destination_id {where}",
        parameters,
    ).fetchone()["count"]
    rows = db.execute(
        f"SELECT c.id, c.booking_id, b.full_name, b.email, d.name AS destination_name, c.reason, c.status, c.created_at FROM booking_cancellations c JOIN bookings b ON b.id = c.booking_id JOIN destinations d ON d.id = b.destination_id {where} ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return AdminCancellationPage(
        items=[AdminCancellationOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.post(
    "/admin/cancellations/{cancellation_id}/status",
    response_model=CancellationStatusOut,
    tags=["admin"],
    summary="Update cancellation status",
    dependencies=[Depends(require_admin_v2)],
)
def update_cancellation_status_v2(cancellation_id: int, payload: CancellationStatusIn):
    db = get_db()
    cancellation = db.execute("SELECT id, booking_id, status FROM booking_cancellations WHERE id = ?", (cancellation_id,)).fetchone()
    if cancellation is None:
        raise HTTPException(status_code=404, detail="Cancellation not found")
    db.execute("UPDATE booking_cancellations SET status = ? WHERE id = ?", (payload.status, cancellation_id))
    _write_admin_audit("cancellation.status_changed", "cancellation", cancellation_id, {"from": cancellation["status"], "to": payload.status, "booking_id": cancellation["booking_id"]})
    db.commit()
    return CancellationStatusOut(id=cancellation_id, status=payload.status)


@router.get(
    "/admin/newsletter-subscribers",
    response_model=AdminNewsletterPage,
    tags=["admin"],
    summary="List newsletter subscribers",
    dependencies=[Depends(require_admin_v2)],
)
def list_newsletter_subscribers_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    active: int | None = Query(default=None, ge=0, le=1),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if q.strip():
        conditions.append("email LIKE ?")
        parameters.append(f"%{q.strip()}%")
    if active is not None:
        conditions.append("active = ?")
        parameters.append(active)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) AS count FROM newsletter_subscribers {where}", parameters).fetchone()["count"]
    rows = db.execute(
        f"SELECT id, email, active, subscribed_at FROM newsletter_subscribers {where} ORDER BY subscribed_at DESC, id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return AdminNewsletterPage(
        items=[AdminNewsletterOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.get(
    "/admin/reviews",
    response_model=AdminReviewPage,
    tags=["admin"],
    summary="List destination reviews for moderation",
    dependencies=[Depends(require_admin_v2)],
)
def list_admin_reviews_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    approved: int | None = Query(default=None, ge=0, le=1),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if q.strip():
        value = f"%{q.strip()}%"
        conditions.append("(r.full_name LIKE ? OR r.comment LIKE ? OR d.name LIKE ?)")
        parameters.extend([value] * 3)
    if approved is not None:
        conditions.append("r.approved = ?")
        parameters.append(approved)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(
        f"SELECT COUNT(*) AS count FROM destination_reviews r JOIN destinations d ON d.id = r.destination_id {where}",
        parameters,
    ).fetchone()["count"]
    rows = db.execute(
        f"SELECT r.id, r.full_name, d.name AS destination_name, r.rating, r.comment, r.approved, r.created_at, (SELECT COUNT(*) FROM review_votes v WHERE v.review_id = r.id) AS helpful_count FROM destination_reviews r JOIN destinations d ON d.id = r.destination_id {where} ORDER BY r.approved ASC, r.created_at DESC, r.id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return AdminReviewPage(
        items=[AdminReviewOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.put(
    "/admin/destinations/{slug}",
    response_model=DestinationOut,
    tags=["admin"],
    summary="Create or update a curated destination",
    dependencies=[Depends(require_admin_v2)],
)
def upsert_destination_v2(slug: str, payload: DestinationAdminIn):
    normalized_slug = slug.strip().lower()
    if not normalized_slug or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789-" for character in normalized_slug):
        raise HTTPException(status_code=422, detail="Destination slug may contain lowercase letters, numbers and hyphens only")
    db = get_db()
    db.execute(
        """
        INSERT INTO destinations
            (slug, name, state, description, price, duration, category, image, latitude, longitude, timezone, external_place_id, data_source, last_synced_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(slug) DO UPDATE SET
            name = excluded.name,
            state = excluded.state,
            description = excluded.description,
            price = excluded.price,
            duration = excluded.duration,
            category = excluded.category,
            image = excluded.image,
            latitude = excluded.latitude,
            longitude = excluded.longitude,
            timezone = excluded.timezone,
            external_place_id = excluded.external_place_id,
            data_source = excluded.data_source,
            last_synced_at = excluded.last_synced_at
        """,
        (
            normalized_slug,
            payload.name.strip(),
            payload.state.strip(),
            payload.description.strip(),
            payload.price,
            payload.duration.strip(),
            payload.category.strip(),
            payload.image,
            payload.latitude,
            payload.longitude,
            payload.timezone,
            payload.external_place_id,
            payload.data_source.strip(),
        ),
    )
    db.commit()
    row = db.execute("SELECT * FROM destinations WHERE slug = ?", (normalized_slug,)).fetchone()
    _write_admin_audit("destination.upserted", "destination", row["id"], {"slug": normalized_slug, "data_source": payload.data_source.strip()})
    db.commit()
    return DestinationOut.model_validate(dict(row))


@router.get(
    "/admin/destinations",
    response_model=DestinationPage,
    tags=["admin"],
    summary="List destinations for administration",
    dependencies=[Depends(require_admin_v2)],
)
def list_admin_destinations_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    source: str = Query(default="", max_length=40),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if q.strip():
        value = f"%{q.strip()}%"
        conditions.append("(name LIKE ? OR state LIKE ? OR slug LIKE ?)")
        parameters.extend([value, value, value])
    if source.strip():
        conditions.append("LOWER(data_source) = LOWER(?)")
        parameters.append(source.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) AS count FROM destinations {where}", parameters).fetchone()["count"]
    rows = db.execute(
        f"SELECT * FROM destinations {where} ORDER BY name LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return DestinationPage(
        items=[DestinationOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.get(
    "/admin/provider-cache",
    response_model=ProviderCacheStatsOut,
    tags=["admin"],
    summary="Inspect provider cache health",
    dependencies=[Depends(require_admin_v2)],
)
def provider_cache_stats_v2():
    db = get_db()
    total = db.execute("SELECT COUNT(*) AS count FROM provider_cache").fetchone()["count"]
    provider_rows = db.execute("SELECT provider, COUNT(*) AS count FROM provider_cache GROUP BY provider ORDER BY provider").fetchall()
    bounds = db.execute("SELECT MIN(fetched_at) AS oldest, MAX(fetched_at) AS newest FROM provider_cache").fetchone()
    return ProviderCacheStatsOut(
        total_entries=total,
        providers={row["provider"]: row["count"] for row in provider_rows},
        oldest=bounds["oldest"],
        newest=bounds["newest"],
    )


@router.get(
    "/admin/audit",
    response_model=AuditLogPage,
    tags=["admin"],
    summary="List operational audit events",
    dependencies=[Depends(require_admin_v2)],
)
def list_audit_logs_v2(
    response: Response,
    action: str = Query(default="", max_length=80),
    entity_type: str = Query(default="", max_length=40),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if action.strip():
        conditions.append("action = ?")
        parameters.append(action.strip())
    if entity_type.strip():
        conditions.append("entity_type = ?")
        parameters.append(entity_type.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) AS count FROM audit_logs {where}", parameters).fetchone()["count"]
    rows = db.execute(
        f"SELECT * FROM audit_logs {where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    items = []
    for row in rows:
        try:
            details = json.loads(row["details"])
        except (TypeError, json.JSONDecodeError):
            details = {}
        items.append(AuditLogOut(
            id=row["id"],
            action=row["action"],
            entity_type=row["entity_type"],
            entity_id=row["entity_id"],
            details=details if isinstance(details, dict) else {},
            created_at=row["created_at"],
        ))
    _set_pagination_headers(response, page, limit, total, pages)
    return AuditLogPage(items=items, page=page, per_page=limit, total=total, pages=pages)


@router.get(
    "/admin/audit.csv",
    tags=["admin"],
    summary="Export operational audit events",
    dependencies=[Depends(require_admin_v2)],
)
def export_admin_audit_v2():
    rows = get_db().execute(
        "SELECT id, action, entity_type, entity_id, details, created_at FROM audit_logs ORDER BY created_at DESC, id DESC"
    ).fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(("id", "action", "entity_type", "entity_id", "details", "created_at"))
    writer.writerows((row[key] for key in ("id", "action", "entity_type", "entity_id", "details", "created_at")) for row in rows)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=roamly-audit.csv", "Cache-Control": "no-store"},
    )


@router.get(
    "/admin/summary",
    response_model=AdminSummaryOut,
    tags=["admin"],
    summary="Get admin dashboard summary",
    dependencies=[Depends(require_admin_v2)],
)
def admin_summary_v2():
    db = get_db()
    status_rows = db.execute("SELECT status, COUNT(*) AS count FROM bookings GROUP BY status").fetchall()
    destination_rows = db.execute(
        "SELECT d.name, COUNT(*) AS count FROM bookings b JOIN destinations d ON d.id = b.destination_id GROUP BY d.id ORDER BY count DESC LIMIT 5"
    ).fetchall()
    return AdminSummaryOut(
        bookings_by_status={row["status"]: row["count"] for row in status_rows},
        top_destinations=[AdminTopDestinationOut(name=row["name"], count=row["count"]) for row in destination_rows],
        contact_messages=db.execute("SELECT COUNT(*) AS count FROM contact_messages").fetchone()["count"],
        newsletter_subscribers=db.execute("SELECT COUNT(*) AS count FROM newsletter_subscribers WHERE active = 1").fetchone()["count"],
        approved_reviews=db.execute("SELECT COUNT(*) AS count FROM destination_reviews WHERE approved = 1").fetchone()["count"],
        unread_contact_messages=db.execute("SELECT COUNT(*) AS count FROM contact_messages WHERE status = 'new'").fetchone()["count"],
        pending_cancellations=db.execute("SELECT COUNT(*) AS count FROM booking_cancellations WHERE status = 'requested'").fetchone()["count"],
    )


@router.get(
    "/admin/contact-messages",
    response_model=ContactMessagePage,
    tags=["admin"],
    summary="List contact messages",
    dependencies=[Depends(require_admin_v2)],
)
def list_contact_messages_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", pattern="^(|new|read)$"),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if q.strip():
        value = f"%{q.strip()}%"
        conditions.append("(full_name LIKE ? OR email LIKE ? OR subject LIKE ? OR message LIKE ?)")
        parameters.extend([value] * 4)
    if status:
        conditions.append("status = ?")
        parameters.append(status)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) AS count FROM contact_messages {where}", parameters).fetchone()["count"]
    rows = db.execute(
        f"SELECT * FROM contact_messages {where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return ContactMessagePage(
        items=[ContactMessageOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.post(
    "/admin/contact-messages/{message_id}/read",
    response_model=ContactStatusOut,
    tags=["admin"],
    summary="Mark a contact message as read",
    dependencies=[Depends(require_admin_v2)],
)
def mark_contact_message_read_v2(message_id: int):
    db = get_db()
    cursor = db.execute("UPDATE contact_messages SET status = 'read' WHERE id = ?", (message_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Contact message not found")
    _write_admin_audit("contact.read", "contact_message", message_id)
    db.commit()
    return ContactStatusOut(id=message_id, status="read")


@router.post(
    "/admin/reviews/{review_id}/moderate",
    response_model=ReviewModerationOut,
    tags=["admin"],
    summary="Moderate a destination review",
    dependencies=[Depends(require_admin_v2)],
)
def moderate_review_v2(review_id: int, payload: ReviewModerationIn):
    db = get_db()
    review = db.execute("SELECT id, approved FROM destination_reviews WHERE id = ?", (review_id,)).fetchone()
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    db.execute("UPDATE destination_reviews SET approved = ? WHERE id = ?", (int(payload.approved), review_id))
    _write_admin_audit("review.moderated", "review", review_id, {"from": bool(review["approved"]), "approved": payload.approved})
    db.commit()
    return ReviewModerationOut(id=review_id, approved=payload.approved)


@router.get(
    "/admin/review-reports",
    response_model=AdminReviewReportPage,
    tags=["admin"],
    summary="List review reports",
    dependencies=[Depends(require_admin_v2)],
)
def list_review_reports_v2(
    response: Response,
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=30),
    limit: int = Query(default=50, ge=1, le=100),
    page: int = Query(default=1, ge=1),
):
    conditions = []
    parameters = []
    if q.strip():
        value = f"%{q.strip()}%"
        conditions.append("(r.full_name LIKE ? OR r.comment LIKE ? OR d.name LIKE ? OR p.reason LIKE ?)")
        parameters.extend([value] * 4)
    if status.strip():
        conditions.append("p.status = ?")
        parameters.append(status.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    db = get_db()
    total = db.execute(
        f"SELECT COUNT(*) AS count FROM review_reports p JOIN destination_reviews r ON r.id = p.review_id JOIN destinations d ON d.id = r.destination_id {where}",
        parameters,
    ).fetchone()["count"]
    rows = db.execute(
        f"SELECT p.id, p.review_id, r.full_name, r.comment, d.name AS destination_name, p.reason, p.status, p.created_at FROM review_reports p JOIN destination_reviews r ON r.id = p.review_id JOIN destinations d ON d.id = r.destination_id {where} ORDER BY p.created_at DESC, p.id DESC LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    pages = (total + limit - 1) // limit if total else 0
    _set_pagination_headers(response, page, limit, total, pages)
    return AdminReviewReportPage(
        items=[AdminReviewReportOut.model_validate(dict(row)) for row in rows],
        page=page,
        per_page=limit,
        total=total,
        pages=pages,
    )


@router.post(
    "/admin/review-reports/{report_id}/status",
    response_model=ReviewReportStatusOut,
    tags=["admin"],
    summary="Update review report status",
    dependencies=[Depends(require_admin_v2)],
)
def update_review_report_status_v2(report_id: int, payload: ReviewReportStatusIn):
    db = get_db()
    report = db.execute("SELECT id, status FROM review_reports WHERE id = ?", (report_id,)).fetchone()
    if report is None:
        raise HTTPException(status_code=404, detail="Review report not found")
    db.execute("UPDATE review_reports SET status = ? WHERE id = ?", (payload.status, report_id))
    _write_admin_audit("review_report.status_changed", "review_report", report_id, {"from": report["status"], "to": payload.status})
    db.commit()
    return ReviewReportStatusOut(id=report_id, status=payload.status)


@router.post(
    "/admin/provider-cache/clear",
    response_model=CacheClearOut,
    tags=["admin"],
    summary="Clear provider response cache",
    dependencies=[Depends(require_admin_v2)],
)
def clear_provider_cache_v2(provider: str = Query(default="", max_length=40)):
    normalized_provider = provider.strip() or None
    removed = clear_provider_cache(normalized_provider)
    _write_admin_audit("provider_cache.cleared", "provider_cache", details={"provider": normalized_provider, "removed_entries": removed})
    get_db().commit()
    return CacheClearOut(status="cleared", removed_entries=removed)


@router.post(
    "/admin/provider-cache/prune",
    response_model=CachePruneOut,
    tags=["admin"],
    summary="Prune stale provider responses",
    dependencies=[Depends(require_admin_v2)],
)
def prune_provider_cache_v2(max_age_seconds: int = Query(default=86_400, ge=60, le=31_536_000)):
    removed = prune_provider_cache(max_age_seconds)
    _write_admin_audit("provider_cache.pruned", "provider_cache", details={"max_age_seconds": max_age_seconds, "removed_entries": removed})
    get_db().commit()
    return CachePruneOut(status="pruned", removed_entries=removed, max_age_seconds=max_age_seconds)


@router.post(
    "/admin/destinations/bulk",
    response_model=DestinationBulkOut,
    status_code=201,
    tags=["admin"],
    summary="Create or update destinations in bulk",
    dependencies=[Depends(require_admin_v2)],
)
def bulk_upsert_destinations_v2(payload: DestinationBulkIn):
    for item in payload.items:
        upsert_destination_v2(item.slug, DestinationAdminIn.model_validate(item.model_dump(exclude={"slug"})))
    return DestinationBulkOut(status="processed", processed=len(payload.items))
