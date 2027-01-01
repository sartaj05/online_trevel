"""Web routes for the public travel experience."""

import csv
import hashlib
import json
import re
import secrets
import hmac
from io import StringIO
from datetime import date, timedelta

from .compat import FastAPIRouter, Response, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from .db import get_db, release_booking_capacity, reserve_booking_capacity
from .email_service import notify_booking_created, notify_booking_status_changed, notify_contact_received
from .razorpay_service import booking_payment_token
from .turnstile_service import allow_public_form

main = FastAPIRouter()


def _require_admin():
    configured_token = current_app.config.get("ADMIN_TOKEN")
    if not configured_token:
        abort(503, description="Admin access is not configured.")
    supplied_token = request.headers.get("X-Admin-Token", "")
    if not supplied_token or not hmac.compare_digest(supplied_token, configured_token):
        abort(401)


def _client_ip():
    raw_request = getattr(request, "raw", None)
    client = getattr(raw_request, "client", None)
    return getattr(client, "host", "") if client else ""


def _write_audit(action, entity_type, entity_id=None, details=None):
    get_db().execute(
        "INSERT INTO audit_logs (action, entity_type, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity_type, entity_id, json.dumps(details or {}, sort_keys=True)),
    )


@main.app_context_processor
def inject_globals():
    return {
        "current_year": date.today().year,
        "contact_email": current_app.config.get("CONTACT_EMAIL", ""),
        "razorpay_enabled": bool(
            current_app.config.get("RAZORPAY_ENABLED")
            and current_app.config.get("RAZORPAY_KEY_ID")
            and current_app.config.get("RAZORPAY_KEY_SECRET")
        ),
        "razorpay_key_id": current_app.config.get("RAZORPAY_KEY_ID", ""),
        "turnstile_enabled": bool(current_app.config.get("TURNSTILE_ENABLED")),
        "turnstile_site_key": current_app.config.get("TURNSTILE_SITE_KEY", ""),
    }


def _get_destination(slug):
    destination = get_db().execute(
        "SELECT * FROM destinations WHERE slug = ?", (slug,)
    ).fetchone()
    if destination is None:
        abort(404)
    return destination


def _booking_calendar_token(booking):
    value = f"{booking['id']}:{booking['email']}".encode("utf-8")
    return hmac.new(current_app.config["SECRET_KEY"].encode("utf-8"), value, hashlib.sha256).hexdigest()


def _booking_cancellation_token(booking):
    value = f"cancel:{booking['id']}:{booking['email']}".encode("utf-8")
    return hmac.new(current_app.config["SECRET_KEY"].encode("utf-8"), value, hashlib.sha256).hexdigest()


@main.get("/")
def home():
    db = get_db()
    destinations = db.execute(
        "SELECT * FROM destinations ORDER BY id LIMIT 3"
    ).fetchall()
    destination_count = db.execute("SELECT COUNT(*) AS count FROM destinations").fetchone()["count"]
    return render_template("home.html", destinations=destinations, destination_count=destination_count)


@main.get("/destinations")
def destinations():
    db = get_db()
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 6
    total = db.execute("SELECT COUNT(*) AS count FROM destinations").fetchone()["count"]
    sort = request.args.get("sort", "featured")
    order_clause = {"price_asc": "price ASC", "price_desc": "price DESC", "name": "name ASC"}.get(sort, "id ASC")
    items = db.execute(
        f"SELECT * FROM destinations ORDER BY {order_clause} LIMIT ? OFFSET ?",
        (per_page, (page - 1) * per_page),
    ).fetchall()
    categories = sorted({item["category"] for item in db.execute("SELECT category FROM destinations")})
    return render_template("destinations.html", destinations=items, categories=categories, page=page, has_previous=page > 1, has_next=page * per_page < total, sort=sort)


@main.get("/saved")
def saved_trips():
    return render_template("saved.html")


@main.get("/destinations/<slug>")
def destination_detail(slug):
    destination = _get_destination(slug)
    db = get_db()
    related_destinations = db.execute(
        """
        SELECT * FROM destinations
        WHERE category = ? AND slug != ?
        ORDER BY id LIMIT 3
        """,
        (destination["category"], destination["slug"]),
    ).fetchall()
    reviews = db.execute(
        "SELECT r.*, (SELECT COUNT(*) FROM review_votes v WHERE v.review_id = r.id) AS helpful_count FROM destination_reviews r WHERE r.destination_id = ? AND r.approved = 1 ORDER BY r.created_at DESC, r.id DESC",
        (destination["id"],),
    ).fetchall()
    review_summary = db.execute(
        "SELECT COUNT(*) AS count, COALESCE(ROUND(AVG(rating), 1), 0) AS average FROM destination_reviews WHERE destination_id = ? AND approved = 1",
        (destination["id"],),
    ).fetchone()
    return render_template(
        "destination_detail.html",
        destination=destination,
        related_destinations=related_destinations,
        reviews=reviews,
        review_summary=review_summary,
    )


@main.post("/destinations/<slug>/reviews")
def add_review(slug):
    destination = _get_destination(slug)
    if not hmac.compare_digest(request.form.get("_csrf", ""), session.get("csrf_token", "")):
        abort(400)
    full_name = request.form.get("full_name", "").strip()
    comment = request.form.get("comment", "").strip()
    try:
        rating = int(request.form.get("rating", ""))
    except ValueError:
        rating = 0
    errors = []
    if len(full_name) < 2:
        errors.append("Please enter your name.")
    if not 1 <= rating <= 5:
        errors.append("Please choose a rating from 1 to 5.")
    if not 10 <= len(comment) <= 1000:
        errors.append("Review must be between 10 and 1,000 characters.")
    if errors:
        for error in errors:
            flash(error, "error")
    else:
        get_db().execute(
            "INSERT INTO destination_reviews (destination_id, full_name, rating, comment) VALUES (?, ?, ?, ?)",
            (destination["id"], full_name, rating, comment),
        )
        get_db().commit()
        flash("Thanks for sharing your perspective.", "success")
    return redirect(url_for("main.destination_detail", slug=slug))


@main.get("/about")
def about():
    return render_template("about.html")


@main.get("/faq")
def faq():
    questions = [
        ("Is this a payment page?", "No. The trip planner saves a request so the route can be refined before any payment conversation."),
        ("Can I change my dates?", "Yes. Send a contact message with your reference and preferred dates, and the team can update the request."),
        ("How are starting prices calculated?", "They are destination-level starting estimates multiplied by the number of travellers. The final plan can change with the route and dates."),
        ("Where are saved trips stored?", "Saved trips are stored in this browser using local storage. They are not tied to an account."),
    ]
    return render_template("faq.html", questions=questions)


@main.get("/privacy")
def privacy_policy():
    return render_template("privacy.html")


@main.get("/terms")
def terms():
    return render_template("terms.html")


@main.get("/cancellation-policy")
def cancellation_policy():
    return render_template("cancellation_policy.html")


@main.route("/contact", methods=("GET", "POST"))
def contact():
    if request.method == "POST":
        if not hmac.compare_digest(request.form.get("_csrf", ""), session.get("csrf_token", "")):
            abort(400)
        if not allow_public_form(
            current_app.config,
            request.form.get("website", ""),
            request.form.get("cf-turnstile-response", ""),
            _client_ip(),
        ):
            flash("Please complete the human verification and try again.", "error")
            return render_template("contact.html"), 400
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        subject = request.form.get("subject", "General enquiry").strip() or "General enquiry"
        message = request.form.get("message", "").strip()
        errors = []
        if len(full_name) < 2:
            errors.append("Please enter your name.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append("Please enter a valid email address.")
        if not 20 <= len(message) <= 2000:
            errors.append("Message must be between 20 and 2,000 characters.")
        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("contact.html"), 400
        db = get_db()
        cursor = db.execute(
            "INSERT INTO contact_messages (full_name, email, subject, message) VALUES (?, ?, ?, ?)",
            (full_name, email, subject[:120], message),
        )
        db.commit()
        contact_message = db.execute("SELECT * FROM contact_messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
        notify_contact_received(current_app.config, contact_message)
        flash("Thanks — your message has been received.", "success")
        return redirect(url_for("main.contact"))
    return render_template("contact.html")


@main.post("/api/v1/contact")
def contact_api():
    payload = request.get_json(silent=True) or {}
    if not allow_public_form(
        current_app.config,
        payload.get("website", ""),
        payload.get("turnstile_token", ""),
        _client_ip(),
    ):
        return jsonify({"error": "human verification failed"}), 400
    full_name = str(payload.get("full_name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    subject = str(payload.get("subject", "General enquiry")).strip() or "General enquiry"
    message = str(payload.get("message", "")).strip()
    if len(full_name) < 2 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not 20 <= len(message) <= 2000:
        return jsonify({"error": "full_name, valid email, and a 20-2,000 character message are required"}), 400
    db = get_db()
    cursor = db.execute(
        "INSERT INTO contact_messages (full_name, email, subject, message) VALUES (?, ?, ?, ?)",
        (full_name, email, subject[:120], message),
    )
    db.commit()
    contact_message = db.execute("SELECT * FROM contact_messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
    notify_contact_received(current_app.config, contact_message)
    return jsonify({"id": cursor.lastrowid, "status": "received"}), 201


@main.post("/subscribe")
def subscribe():
    if not hmac.compare_digest(request.form.get("_csrf", ""), session.get("csrf_token", "")):
        abort(400)
    email = request.form.get("email", "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        flash("Please enter a valid email address.", "error")
        return redirect(request.referrer or url_for("main.home"))
    cursor = get_db().execute(
        "INSERT OR IGNORE INTO newsletter_subscribers (email) VALUES (?)", (email,)
    )
    get_db().commit()
    flash(
        "You are on the list — we will send occasional travel notes."
        if cursor.rowcount
        else "That email is already subscribed.",
        "success",
    )
    return redirect(request.referrer or url_for("main.home"))


@main.post("/api/v1/newsletter/unsubscribe")
def unsubscribe_newsletter():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"error": "a valid email address is required"}), 400
    db = get_db()
    cursor = db.execute("UPDATE newsletter_subscribers SET active = 0 WHERE email = ?", (email,))
    db.commit()
    return jsonify({"status": "unsubscribed" if cursor.rowcount else "not_found"})


@main.get("/gallery")
def gallery():
    images = [
        ("360_F_268469589_VvEHj4KzwGo5KIUIbVkhpn4Ew4BJQCvm.jpg", "A quiet mountain morning"),
        ("6054be58240000760a25f476.jpg", "Blue water and open skies"),
        ("Uttrakhand-view.jpg", "Uttarakhand in the clouds"),
        ("calm-water-in-european-city.jpg", "A slow city evening"),
        ("fairy.jpg", "A fairytale landscape"),
        ("travelpersonal1.jpg", "The joy of the road"),
        ("MANALI.jpg", "Manali valley views"),
        ("istockphoto-611295150-612x612.jpg", "Forest trail"),
        ("nature-water-travel-sky-thumbnail.jpg", "Water, sky and space"),
        ("tourist-makes-photo-phone-memory-beautiful-view-hills-cappadocia-turkey-travel-tourism-girl-vacation-134793465.jpg", "Memories worth keeping"),
        ("pithorgarh.jpg", "A hidden Himalayan corner"),
        ("group-young-friends-hiking-countryside-multiracial-happy-people-travelling-nature-traveling-151497352.jpg", "Go further together"),
    ]
    return render_template("gallery.html", images=images)


@main.get("/blog")
def blog():
    articles = [
        {
            "tag": "Planning",
            "title": "How to plan a mountain escape without rushing it",
            "excerpt": "A practical way to balance routes, rest days and the experiences you actually want to remember.",
            "image": "best-landscape-photography-locations-australia-13-900x600.jpg",
        },
        {
            "tag": "Culture",
            "title": "Travel with curiosity, not a checklist",
            "excerpt": "The best trips leave space for local food, unexpected conversations and a little less certainty.",
            "image": "3-holi-festival-india.jpg",
        },
        {
            "tag": "Wellbeing",
            "title": "Why changing your view can change your day",
            "excerpt": "Small breaks from routine can create the clarity we keep looking for at home.",
            "image": "photo-1506869640319-fe1a24fd76dc.jpg",
        },
    ]
    return render_template("blog.html", articles=articles)


@main.route("/book", methods=("GET", "POST"))
def book():
    db = get_db()
    destinations = db.execute("SELECT * FROM destinations ORDER BY name").fetchall()
    form = request.form
    status_code = 200
    idempotency_key = request.headers.get("Idempotency-Key", "").strip()[:120] or None

    if request.method == "POST":
        submitted_token = form.get("_csrf", "")
        expected_token = session.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(submitted_token, expected_token):
            abort(400)
        if not allow_public_form(
            current_app.config,
            form.get("website", ""),
            form.get("cf-turnstile-response", ""),
            _client_ip(),
        ):
            flash("Please complete the human verification and try again.", "error")
            return render_template(
                "book.html",
                destinations=destinations,
                min_date=date.today().isoformat(),
                max_date=(date.today() + timedelta(days=365)).isoformat(),
            ), 400
        if idempotency_key:
            existing = db.execute(
                "SELECT id FROM bookings WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing is not None:
                return redirect(url_for("main.booking_success", booking_id=existing["id"]))

        errors = []
        full_name = form.get("full_name", "").strip()
        email = form.get("email", "").strip().lower()
        phone = form.get("phone", "").strip()
        notes = form.get("notes", "").strip()

        try:
            destination_id = int(form.get("destination_id", ""))
            destination = db.execute(
                "SELECT * FROM destinations WHERE id = ?", (destination_id,)
            ).fetchone()
        except (TypeError, ValueError):
            destination_id = None
            destination = None

        try:
            travelers = int(form.get("travelers", ""))
        except (TypeError, ValueError):
            travelers = 0

        departure_date = form.get("departure_date", "").strip()
        if len(full_name) < 2:
            errors.append("Please enter your full name.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append("Please enter a valid email address.")
        if not re.fullmatch(r"[+()\-\s\d]{7,20}", phone):
            errors.append("Please enter a valid phone number.")
        if destination is None:
            errors.append("Please choose a destination.")
        if not 1 <= travelers <= 20:
            errors.append("Travellers must be between 1 and 20.")

        try:
            selected_date = date.fromisoformat(departure_date)
            if selected_date < date.today():
                errors.append("Departure date cannot be in the past.")
        except ValueError:
            errors.append("Please choose a valid departure date.")

        if len(notes) > 1000:
            errors.append("Notes must be 1,000 characters or fewer.")

        duplicate_found = False
        if not errors:
            duplicate = db.execute(
                """
                SELECT id FROM bookings
                WHERE destination_id = ? AND email = ? AND departure_date = ?
                  AND status = 'pending'
                LIMIT 1
                """,
                (destination_id, email, departure_date),
            ).fetchone()
            if duplicate is not None:
                duplicate_found = True
                errors.append("A similar pending request already exists for this destination and date.")

        if not errors and not reserve_booking_capacity(destination_id, departure_date, travelers):
            errors.append("This destination is full for the selected departure date.")

        if not errors:
            quoted_amount = destination["price"] * travelers
            cursor = db.execute(
                """
                INSERT INTO bookings
                    (destination_id, full_name, email, phone, travelers, departure_date, notes, quoted_amount, idempotency_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (destination_id, full_name, email, phone, travelers, departure_date, notes, quoted_amount, idempotency_key),
            )
            db.commit()
            booking = db.execute(
                "SELECT b.*, d.name AS destination_name FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
                (cursor.lastrowid,),
            ).fetchone()
            notify_booking_created(current_app.config, booking)
            return redirect(url_for("main.booking_success", booking_id=cursor.lastrowid))

        for error in errors:
            flash(error, "error")
        status_code = 409 if duplicate_found else 400

    return render_template(
        "book.html",
        destinations=destinations,
        min_date=date.today().isoformat(),
        max_date=(date.today() + timedelta(days=365)).isoformat(),
    ), status_code


@main.get("/booking-status")
def booking_status():
    return render_template("booking_status.html")


@main.get("/booking/<int:booking_id>/success")
def booking_success(booking_id):
    booking = get_db().execute(
        """
        SELECT b.*, d.name AS destination_name
        FROM bookings b
        JOIN destinations d ON d.id = b.destination_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()
    if booking is None:
        abort(404)
    return render_template(
        "booking_success.html",
        booking=booking,
        calendar_token=_booking_calendar_token(booking),
        cancellation_token=_booking_cancellation_token(booking),
        payment_token=booking_payment_token(current_app.config["SECRET_KEY"], booking["id"], booking["email"]),
    )


@main.route("/booking/<int:booking_id>/cancel", methods=("GET", "POST"))
def booking_cancel_page(booking_id):
    booking = get_db().execute(
        "SELECT b.*, d.name AS destination_name FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    token = request.args.get("token", "")
    if booking is None or not hmac.compare_digest(token, _booking_cancellation_token(booking)):
        abort(404)
    if request.method == "POST":
        if not hmac.compare_digest(request.form.get("_csrf", ""), session.get("csrf_token", "")):
            abort(400)
        reason = request.form.get("reason", "").strip()
        if len(reason) < 5:
            flash("Please share a short reason for the cancellation request.", "error")
            return render_template("booking_cancel.html", booking=booking, token=token), 400
        if booking["status"] in {"cancelled", "completed"}:
            flash("This request can no longer be cancelled.", "error")
        elif get_db().execute("SELECT 1 FROM booking_cancellations WHERE booking_id = ? AND status = 'requested'", (booking_id,)).fetchone():
            flash("A cancellation request is already waiting for the team.", "success")
        else:
            get_db().execute("INSERT INTO booking_cancellations (booking_id, reason) VALUES (?, ?)", (booking_id, reason[:500]))
            get_db().commit()
            flash("Your cancellation request has been sent to the Roamly team.", "success")
        return redirect(url_for("main.booking_success", booking_id=booking_id))
    return render_template("booking_cancel.html", booking=booking, token=token)


@main.get("/booking/<int:booking_id>/calendar.ics")
def booking_calendar(booking_id):
    booking = get_db().execute(
        "SELECT b.*, d.name AS destination_name FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    token = request.args.get("token", "")
    if booking is None or not hmac.compare_digest(token, _booking_calendar_token(booking) if booking else ""):
        abort(404)
    body = "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nSUMMARY:Roamly trip request — {}\nDTSTART;VALUE=DATE:{}\nDESCRIPTION:Roamly booking reference TRV-{:05d}\nEND:VEVENT\nEND:VCALENDAR\n".format(booking["destination_name"], booking["departure_date"].replace("-", ""), booking["id"])
    response = Response(body, mimetype="text/calendar")
    response.headers["Content-Disposition"] = f"attachment; filename=roamly-trip-{booking_id}.ics"
    return response


@main.get("/api/destinations")
@main.get("/api/v1/destinations")
def destination_api():
    search = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        return jsonify({"error": "limit must be a number"}), 400
    if not 1 <= limit <= 50:
        return jsonify({"error": "limit must be between 1 and 50"}), 400
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        return jsonify({"error": "page must be a number"}), 400
    if page < 1:
        return jsonify({"error": "page must be at least 1"}), 400

    conditions = []
    parameters = []
    if search:
        conditions.append("(name LIKE ? OR state LIKE ? OR description LIKE ?)")
        search_value = f"%{search}%"
        parameters.extend([search_value, search_value, search_value])
    if category:
        conditions.append("LOWER(category) = LOWER(?)")
        parameters.append(category)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    total = get_db().execute(
        f"SELECT COUNT(*) AS count FROM destinations {where_clause}", parameters
    ).fetchone()["count"]
    rows = get_db().execute(
        f"SELECT * FROM destinations {where_clause} ORDER BY id LIMIT ? OFFSET ?",
        (*parameters, limit, (page - 1) * limit),
    ).fetchall()
    response = jsonify([dict(row) for row in rows])
    etag = hashlib.sha256(response.get_data()).hexdigest()
    response.set_etag(etag)
    if request.if_none_match.contains(etag):
        response.status_code = 304
        response.set_data(b"")
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Total-Pages"] = str((total + limit - 1) // limit)
    response.headers["X-Page"] = str(page)
    response.headers["X-Per-Page"] = str(limit)
    return response


@main.get("/api/openapi.json")
def openapi():
    return jsonify(
        {
            "openapi": "3.0.3",
            "info": {
                "title": "Roamly API",
                "version": "1.0.0",
                "description": "Destination discovery and booking operations.",
            },
            "paths": {
                "/api/v1/destinations": {
                    "get": {
                        "summary": "List destinations",
                        "parameters": [
                            {"name": "q", "in": "query", "schema": {"type": "string"}},
                            {"name": "category", "in": "query", "schema": {"type": "string"}},
                            {"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 50}},
                            {"name": "page", "in": "query", "schema": {"type": "integer", "minimum": 1}},
                        ],
                        "responses": {"200": {"description": "Destination list"}},
                    }
                },
                "/api/v1/booking-rules": {"get": {"summary": "Booking constraints", "responses": {"200": {"description": "Current booking rules"}}}},
                "/api/v1/reviews/{review_id}/helpful": {"post": {"summary": "Mark a review helpful", "responses": {"200": {"description": "Updated helpful count"}}}},
                "/api/v1/reviews/{review_id}/report": {"post": {"summary": "Report a review", "responses": {"201": {"description": "Report created"}}}},
                "/api/v1/bookings/{booking_id}/cancellation": {"post": {"summary": "Request booking cancellation", "responses": {"201": {"description": "Cancellation requested"}}}},
                "/health": {"get": {"summary": "Application readiness", "responses": {"200": {"description": "Healthy"}}}},
            },
        }
    )


@main.get("/api/v1/destinations/<slug>")
def destination_api_detail(slug):
    destination = _get_destination(slug)
    review_summary = get_db().execute(
        "SELECT COUNT(*) AS count, COALESCE(ROUND(AVG(rating), 1), 0) AS average FROM destination_reviews WHERE destination_id = ? AND approved = 1",
        (destination["id"],),
    ).fetchone()
    payload = dict(destination)
    payload["reviews"] = {
        "count": review_summary["count"],
        "average": review_summary["average"],
    }
    return jsonify(payload)


@main.get("/api/v1/destinations/<slug>/reviews")
def destination_reviews_api(slug):
    destination = _get_destination(slug)
    rows = get_db().execute(
        "SELECT r.id, r.full_name, r.rating, r.comment, r.created_at, (SELECT COUNT(*) FROM review_votes v WHERE v.review_id = r.id) AS helpful_count FROM destination_reviews r WHERE r.destination_id = ? AND r.approved = 1 ORDER BY r.created_at DESC, r.id DESC",
        (destination["id"],),
    ).fetchall()
    response = jsonify([dict(row) for row in rows])
    response.set_etag(hashlib.sha256(response.get_data()).hexdigest())
    if request.if_none_match.contains(response.get_etag()[0]):
        response.status_code = 304
        response.set_data(b"")
    response.headers["X-Total-Count"] = str(len(rows))
    return response


@main.post("/api/v1/reviews/<int:review_id>/helpful")
def helpful_review_vote(review_id):
    review = get_db().execute("SELECT id FROM destination_reviews WHERE id = ? AND approved = 1", (review_id,)).fetchone()
    if review is None:
        return jsonify({"error": "review not found"}), 404
    voter_token = session.setdefault("voter_token", secrets.token_urlsafe(24))
    get_db().execute("INSERT OR IGNORE INTO review_votes (review_id, voter_token) VALUES (?, ?)", (review_id, voter_token))
    get_db().commit()
    count = get_db().execute("SELECT COUNT(*) AS count FROM review_votes WHERE review_id = ?", (review_id,)).fetchone()["count"]
    return jsonify({"review_id": review_id, "helpful_count": count})


@main.post("/api/v1/reviews/<int:review_id>/report")
def report_review(review_id):
    review = get_db().execute(
        "SELECT id FROM destination_reviews WHERE id = ? AND approved = 1", (review_id,)
    ).fetchone()
    if review is None:
        return jsonify({"error": "review not found"}), 404
    payload = request.get_json(silent=True) or {}
    reason = str(payload.get("reason", "")).strip()
    if len(reason) < 5 or len(reason) > 300:
        return jsonify({"error": "reason must be between 5 and 300 characters"}), 400
    reporter_token = session.setdefault("reporter_token", secrets.token_urlsafe(24))
    db = get_db()
    cursor = db.execute(
        "INSERT OR IGNORE INTO review_reports (review_id, reporter_token, reason) VALUES (?, ?, ?)",
        (review_id, reporter_token, reason),
    )
    db.commit()
    return jsonify({"review_id": review_id, "status": "reported", "created": bool(cursor.rowcount)}), 201


@main.get("/health")
def health():
    try:
        get_db().execute("SELECT 1").fetchone()
    except Exception:
        return jsonify({"status": "degraded", "service": "roamly", "version": current_app.config["APP_VERSION"], "database": "unavailable"}), 503
    return jsonify({"status": "ok", "service": "roamly", "version": current_app.config["APP_VERSION"], "database": "ok"})


@main.get("/api/v1/booking-rules")
def booking_rules_api():
    from datetime import timedelta

    return jsonify({
        "min_departure": date.today().isoformat(),
        "max_departure": (date.today() + timedelta(days=365)).isoformat(),
        "max_travelers": 20,
        "currency": "INR",
    })


@main.post("/api/v1/bookings/<int:booking_id>/cancellation")
def cancellation_request_api(booking_id):
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()
    reason = str(payload.get("reason", "")).strip()
    booking = get_db().execute("SELECT id, email, status FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if booking is None:
        return jsonify({"error": "booking not found"}), 404
    if email != booking["email"] or len(reason) < 5:
        return jsonify({"error": "matching booking email and a reason are required"}), 400
    if booking["status"] in {"cancelled", "completed"}:
        return jsonify({"error": "booking cannot be cancelled in its current status"}), 409
    if get_db().execute("SELECT 1 FROM booking_cancellations WHERE booking_id = ? AND status = 'requested'", (booking_id,)).fetchone():
        return jsonify({"error": "a cancellation request is already open"}), 409
    cursor = get_db().execute(
        "INSERT INTO booking_cancellations (booking_id, reason) VALUES (?, ?)",
        (booking_id, reason[:500]),
    )
    get_db().commit()
    return jsonify({"id": cursor.lastrowid, "status": "requested"}), 201


@main.get("/admin/bookings")
def admin_bookings():
    _require_admin()
    db = get_db()
    search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip().lower()
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 10
    conditions = []
    parameters = []
    if search:
        conditions.append("(b.full_name LIKE ? OR b.email LIKE ? OR b.phone LIKE ? OR d.name LIKE ?)")
        search_value = f"%{search}%"
        parameters.extend([search_value] * 4)
    if status_filter in {"pending", "confirmed", "cancelled", "completed"}:
        conditions.append("b.status = ?")
        parameters.append(status_filter)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    total_filtered = db.execute(
        f"SELECT COUNT(*) AS count FROM bookings b JOIN destinations d ON d.id = b.destination_id {where_clause}",
        parameters,
    ).fetchone()["count"]
    bookings = db.execute(
        f"""
        SELECT b.*, d.name AS destination_name,
               payment.status AS payment_status,
               payment.amount AS payment_amount,
               payment.refunded_amount AS payment_refunded_amount,
               payment.currency AS payment_currency
        FROM bookings b
        JOIN destinations d ON d.id = b.destination_id
        LEFT JOIN (
            SELECT p.*
            FROM payment_orders p
            JOIN (SELECT booking_id, MAX(id) AS id FROM payment_orders GROUP BY booking_id) latest
              ON latest.id = p.id
        ) payment ON payment.booking_id = b.id
        {where_clause}
        ORDER BY b.created_at DESC, b.id DESC
        LIMIT ? OFFSET ?
        """ ,
        (*parameters, per_page, (page - 1) * per_page),
    ).fetchall()
    metrics = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed,
               COALESCE(SUM(quoted_amount), 0) AS quoted_total
        FROM bookings
        """
    ).fetchone()
    return render_template("admin_bookings.html", bookings=bookings, metrics=metrics, search=search, status_filter=status_filter, page=page, total_filtered=total_filtered, has_next=page * per_page < total_filtered, has_previous=page > 1)


@main.get("/admin/bookings.csv")
def admin_bookings_csv():
    _require_admin()
    search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip().lower()
    conditions = []
    parameters = []
    if search:
        conditions.append("(b.full_name LIKE ? OR b.email LIKE ? OR d.name LIKE ?)")
        value = f"%{search}%"
        parameters.extend([value, value, value])
    if status_filter in {"pending", "confirmed", "cancelled", "completed"}:
        conditions.append("b.status = ?")
        parameters.append(status_filter)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = get_db().execute(
        f"""
        SELECT b.id, b.full_name, b.email, b.phone, d.name AS destination,
               b.travelers, b.departure_date, b.quoted_amount, b.status, b.created_at
        FROM bookings b
        JOIN destinations d ON d.id = b.destination_id
        {where}
        ORDER BY b.created_at DESC, b.id DESC
        """, parameters
    ).fetchall()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(("reference", "full_name", "email", "phone", "destination", "travelers", "departure_date", "quoted_amount", "status", "created_at"))
    for row in rows:
        writer.writerow((f"TRV-{row['id']:05d}", *(row[key] for key in ("full_name", "email", "phone", "destination", "travelers", "departure_date", "quoted_amount", "status", "created_at"))))
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=roamly-bookings.csv"
    return response


@main.get("/admin/contact")
def admin_contact():
    _require_admin()
    status_filter = request.args.get("status", "").strip().lower()
    where = "WHERE status = ?" if status_filter in {"new", "read"} else ""
    parameters = (status_filter,) if where else ()
    messages = get_db().execute(
        f"SELECT * FROM contact_messages {where} ORDER BY created_at DESC, id DESC", parameters
    ).fetchall()
    counts = get_db().execute("SELECT status, COUNT(*) AS count FROM contact_messages GROUP BY status").fetchall()
    return render_template("admin_contact.html", messages=messages, status_filter=status_filter, counts={row['status']: row['count'] for row in counts})


@main.post("/api/admin/contact/<int:message_id>/read")
def mark_contact_read(message_id):
    _require_admin()
    db = get_db()
    cursor = db.execute("UPDATE contact_messages SET status = 'read' WHERE id = ?", (message_id,))
    db.commit()
    if cursor.rowcount == 0:
        return jsonify({"error": "message not found"}), 404
    return jsonify({"id": message_id, "status": "read"})


@main.get("/admin/newsletter.csv")
def admin_newsletter_csv():
    _require_admin()
    active_filter = request.args.get("active", "all").strip().lower()
    where = "WHERE active = 1" if active_filter == "active" else "WHERE active = 0" if active_filter == "inactive" else ""
    rows = get_db().execute(
        f"SELECT email, subscribed_at, active FROM newsletter_subscribers {where} ORDER BY subscribed_at DESC"
    ).fetchall()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(("email", "subscribed_at", "active"))
    writer.writerows((row["email"], row["subscribed_at"], row["active"]) for row in rows)
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=roamly-newsletter.csv"
    return response


@main.get("/admin/cancellations")
def admin_cancellations():
    _require_admin()
    cancellations = get_db().execute(
        "SELECT c.*, b.full_name, b.email FROM booking_cancellations c JOIN bookings b ON b.id = c.booking_id ORDER BY c.created_at DESC, c.id DESC"
    ).fetchall()
    return render_template("admin_cancellations.html", cancellations=cancellations)


@main.post("/api/admin/cancellations/<int:cancellation_id>/status")
def update_cancellation_status(cancellation_id):
    _require_admin()
    payload = request.get_json(silent=True) or {}
    status = str(payload.get("status", "")).strip().lower()
    if status not in {"requested", "approved", "rejected"}:
        return jsonify({"error": "status must be requested, approved, or rejected"}), 400
    db = get_db()
    cancellation = db.execute("SELECT id, booking_id, status FROM booking_cancellations WHERE id = ?", (cancellation_id,)).fetchone()
    if cancellation is None:
        return jsonify({"error": "cancellation not found"}), 404
    db.execute("UPDATE booking_cancellations SET status = ? WHERE id = ?", (status, cancellation_id))
    _write_audit("cancellation.status_changed", "cancellation", cancellation_id, {"from": cancellation["status"], "to": status, "booking_id": cancellation["booking_id"]})
    db.commit()
    return jsonify({"id": cancellation_id, "status": status})


@main.get("/admin/reviews")
def admin_reviews():
    _require_admin()
    reviews = get_db().execute(
        "SELECT r.*, d.name AS destination_name FROM destination_reviews r JOIN destinations d ON d.id = r.destination_id ORDER BY r.approved ASC, r.created_at DESC, r.id DESC"
    ).fetchall()
    return render_template("admin_reviews.html", reviews=reviews)


@main.get("/admin/audit")
def admin_audit():
    _require_admin()
    logs = get_db().execute("SELECT * FROM audit_logs ORDER BY created_at DESC, id DESC LIMIT 100").fetchall()
    return render_template("admin_audit.html", logs=logs)


@main.get("/admin/review-reports")
def admin_review_reports():
    _require_admin()
    reports = get_db().execute(
        "SELECT p.*, r.full_name, r.comment, d.name AS destination_name FROM review_reports p JOIN destination_reviews r ON r.id = p.review_id JOIN destinations d ON d.id = r.destination_id ORDER BY p.created_at DESC, p.id DESC"
    ).fetchall()
    return render_template("admin_review_reports.html", reports=reports)


@main.post("/api/admin/bookings/<int:booking_id>/status")
def update_booking_status(booking_id):
    _require_admin()
    payload = request.get_json(silent=True) or {}
    status = str(payload.get("status", "")).lower().strip()
    allowed_statuses = {"pending", "confirmed", "cancelled", "completed"}
    if status not in allowed_statuses:
        return jsonify({"error": "status must be pending, confirmed, cancelled, or completed"}), 400

    db = get_db()
    booking = db.execute(
        "SELECT id, status, destination_id, departure_date, travelers FROM bookings WHERE id = ?",
        (booking_id,),
    ).fetchone()
    if booking is None:
        return jsonify({"error": "booking not found"}), 404
    transitions = {
        "pending": {"pending", "confirmed", "cancelled"},
        "confirmed": {"confirmed", "completed", "cancelled"},
        "cancelled": {"cancelled"},
        "completed": {"completed"},
    }
    if status not in transitions.get(booking["status"], set()):
        return jsonify({"error": f"cannot move booking from {booking['status']} to {status}"}), 409
    db.execute("UPDATE bookings SET status = ? WHERE id = ?", (status, booking_id))
    if status in {"cancelled", "completed"} and booking["status"] in {"pending", "confirmed"}:
        release_booking_capacity(booking["destination_id"], booking["departure_date"], booking["travelers"])
    _write_audit("booking.status_changed", "booking", booking_id, {"from": booking["status"], "to": status})
    db.commit()
    updated_booking = db.execute(
        "SELECT b.*, d.name AS destination_name FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    notify_booking_status_changed(current_app.config, updated_booking, booking["status"])
    return jsonify({"id": booking_id, "status": status})


@main.post("/api/admin/reviews/<int:review_id>/moderate")
def moderate_review(review_id):
    _require_admin()
    payload = request.get_json(silent=True) or {}
    if "approved" not in payload or not isinstance(payload["approved"], bool):
        return jsonify({"error": "approved must be a boolean"}), 400
    db = get_db()
    review = db.execute("SELECT id FROM destination_reviews WHERE id = ?", (review_id,)).fetchone()
    if review is None:
        return jsonify({"error": "review not found"}), 404
    db.execute("UPDATE destination_reviews SET approved = ? WHERE id = ?", (int(payload["approved"]), review_id))
    _write_audit("review.moderated", "review", review_id, {"approved": payload["approved"]})
    db.commit()
    return jsonify({"id": review_id, "approved": payload["approved"]})


@main.get("/api/admin/analytics")
def admin_analytics():
    _require_admin()
    db = get_db()
    status_rows = db.execute("SELECT status, COUNT(*) AS count FROM bookings GROUP BY status").fetchall()
    destination_rows = db.execute(
        "SELECT d.name, COUNT(*) AS count FROM bookings b JOIN destinations d ON d.id = b.destination_id GROUP BY d.id ORDER BY count DESC LIMIT 5"
    ).fetchall()
    return jsonify(
        {
            "bookings_by_status": {row["status"]: row["count"] for row in status_rows},
            "top_destinations": [dict(row) for row in destination_rows],
            "contact_messages": db.execute("SELECT COUNT(*) AS count FROM contact_messages").fetchone()["count"],
            "newsletter_subscribers": db.execute("SELECT COUNT(*) AS count FROM newsletter_subscribers WHERE active = 1").fetchone()["count"],
            "approved_reviews": db.execute("SELECT COUNT(*) AS count FROM destination_reviews WHERE approved = 1").fetchone()["count"],
        }
    )


@main.get("/api/v1/admin/bookings/<int:booking_id>")
def booking_detail_api(booking_id):
    _require_admin()
    booking = get_db().execute(
        "SELECT b.*, d.name AS destination_name, d.state AS destination_state FROM bookings b JOIN destinations d ON d.id = b.destination_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    if booking is None:
        return jsonify({"error": "booking not found"}), 404
    return jsonify(dict(booking))


@main.get("/robots.txt")
def robots():
    body = "User-agent: *\nAllow: /\nSitemap: {}\n".format(
        url_for("main.sitemap", _external=True)
    )
    return Response(body, mimetype="text/plain")


@main.get("/sitemap.xml")
def sitemap():
    urls = [
        url_for("main.home", _external=True),
        url_for("main.destinations", _external=True),
        url_for("main.about", _external=True),
        url_for("main.gallery", _external=True),
        url_for("main.blog", _external=True),
        url_for("main.book", _external=True),
    ]
    urls.extend(
        url_for("main.destination_detail", slug=row["slug"], _external=True)
        for row in get_db().execute("SELECT slug FROM destinations ORDER BY id")
    )
    xml_urls = "".join(f"<url><loc>{url}</loc></url>" for url in urls)
    return Response(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{xml_urls}</urlset>",
        mimetype="application/xml",
    )
