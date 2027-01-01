"""SQLite helpers and initial destination data."""

from contextvars import ContextVar
import json
from pathlib import Path
import re
import sqlite3

CURRENT_SCHEMA_VERSION = 8
_db_context = ContextVar("roamly_db", default=None)
_database_path_context = ContextVar("roamly_database_path", default=None)
_database_url_context = ContextVar("roamly_database_url", default=None)

_POSTGRES_RETURNING_TABLES = {
    "bookings",
    "booking_cancellations",
    "contact_messages",
    "destination_reviews",
    "payment_orders",
}


def postgres_schema_sql():
    """Return the SQLite schema translated to PostgreSQL DDL."""

    schema_path = Path(__file__).with_name("schema.sql")
    schema = schema_path.read_text(encoding="utf-8")
    schema = schema.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
    schema = schema.replace("DEFAULT CURRENT_TIMESTAMP", "DEFAULT CURRENT_TIMESTAMP::text")
    return schema


def _translate_postgres_sql(sql):
    """Translate the small SQLite SQL compatibility surface used by Roamly."""

    translated = sql.strip().rstrip(";")
    had_insert_ignore = bool(re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", translated, re.IGNORECASE))
    translated = re.sub(
        r"\bINSERT\s+OR\s+IGNORE\s+INTO\b",
        "INSERT INTO",
        translated,
        flags=re.IGNORECASE,
    )
    translated = translated.replace("?", "%s")
    translated = translated.replace(
        "strftime('%s', 'now') - strftime('%s', fetched_at)",
        "EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - fetched_at::timestamp))",
    )
    translated = re.sub(r"CURRENT_TIMESTAMP(?!::text)", "CURRENT_TIMESTAMP::text", translated)
    translated = translated.replace(
        "CURRENT_TIMESTAMP::text - fetched_at::timestamp",
        "CURRENT_TIMESTAMP - fetched_at::timestamp",
    )
    if had_insert_ignore and "ON CONFLICT" not in translated.upper():
        translated = f"{translated} ON CONFLICT DO NOTHING"
    should_return_id = False
    if translated.upper().startswith("INSERT INTO") and "RETURNING" not in translated.upper():
        match = re.match(r"INSERT\s+INTO\s+([a-z_]+)", translated, re.IGNORECASE)
        should_return_id = bool(match and match.group(1).lower() in _POSTGRES_RETURNING_TABLES and not had_insert_ignore)
        if should_return_id:
            translated = f"{translated} RETURNING id"
    return translated, should_return_id


class _PostgresCursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def close(self):
        self._cursor.close()


class PostgresConnection:
    """A tiny DB-API compatibility wrapper for the existing query layer."""

    backend = "postgres"

    def __init__(self, database_url):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL support requires psycopg; install requirements.txt before using ROAMLY_DATABASE_URL"
            ) from exc
        self._connection = psycopg.connect(database_url, row_factory=dict_row)

    def execute(self, sql, parameters=()):
        translated, should_return_id = _translate_postgres_sql(sql)
        cursor = self._connection.cursor()
        cursor.execute(translated, parameters)
        lastrowid = None
        if should_return_id:
            row = cursor.fetchone()
            lastrowid = row["id"] if row else None
        return _PostgresCursor(cursor, lastrowid)

    def executemany(self, sql, parameters):
        translated, _ = _translate_postgres_sql(sql)
        cursor = self._connection.cursor()
        cursor.executemany(translated, parameters)
        return _PostgresCursor(cursor)

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                cursor = self.execute(statement)
                cursor.close()

    def commit(self):
        self._connection.commit()

    def close(self):
        self._connection.close()


def _ensure_postgres_payment_schema():
    db = get_db()
    db.execute("ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS captured_at TEXT")
    db.execute("ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS refunded_amount INTEGER NOT NULL DEFAULT 0")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS payment_refunds (
            id BIGSERIAL PRIMARY KEY,
            payment_order_id BIGINT NOT NULL,
            provider_refund_id TEXT UNIQUE,
            receipt TEXT UNIQUE NOT NULL,
            amount INTEGER NOT NULL CHECK(amount > 0),
            currency TEXT NOT NULL DEFAULT 'INR',
            status TEXT NOT NULL DEFAULT 'requested',
            reason TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
            FOREIGN KEY (payment_order_id) REFERENCES payment_orders(id)
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS payment_webhook_events (
            id BIGSERIAL PRIMARY KEY,
            event_id TEXT UNIQUE NOT NULL,
            event_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_payment_refunds_payment_created ON payment_refunds(payment_order_id, created_at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_payment_refunds_status_created ON payment_refunds(status, created_at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_payment_webhook_events_type_created ON payment_webhook_events(event_type, created_at DESC)")
    db.commit()


def _ensure_postgres_availability_schema():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS booking_availability (
            destination_id BIGINT NOT NULL,
            departure_date TEXT NOT NULL,
            capacity INTEGER NOT NULL CHECK(capacity > 0),
            reserved_travelers INTEGER NOT NULL DEFAULT 0 CHECK(reserved_travelers >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
            PRIMARY KEY (destination_id, departure_date),
            FOREIGN KEY (destination_id) REFERENCES destinations(id)
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_booking_availability_date ON booking_availability(departure_date, destination_id)")
    db.commit()


def reserve_booking_capacity(destination_id, departure_date, travelers):
    """Atomically reserve travelers when an admin capacity row exists."""

    db = get_db()
    availability = db.execute(
        "SELECT capacity FROM booking_availability WHERE destination_id = ? AND departure_date = ?",
        (destination_id, departure_date),
    ).fetchone()
    if availability is None:
        return True
    cursor = db.execute(
        """
        UPDATE booking_availability
        SET reserved_travelers = reserved_travelers + ?, updated_at = CURRENT_TIMESTAMP
        WHERE destination_id = ? AND departure_date = ?
          AND reserved_travelers + ? <= capacity
        """,
        (travelers, destination_id, departure_date, travelers),
    )
    return bool(cursor.rowcount)


def release_booking_capacity(destination_id, departure_date, travelers):
    """Release a reservation when a booking is cancelled or completed."""

    get_db().execute(
        """
        UPDATE booking_availability
        SET reserved_travelers = CASE
                WHEN reserved_travelers >= ? THEN reserved_travelers - ?
                ELSE 0
            END,
            updated_at = CURRENT_TIMESTAMP
        WHERE destination_id = ? AND departure_date = ?
        """,
        (travelers, travelers, destination_id, departure_date),
    )


DESTINATIONS = [
    (
        "kashmir",
        "Snow Valley, Kashmir",
        "Jammu & Kashmir",
        "A calm escape of alpine lakes, pine forests and snow-covered peaks.",
        18500,
        "5 days",
        "Mountains",
        "download.jpg",
    ),
    (
        "yumthang-valley",
        "Yumthang Valley",
        "Sikkim",
        "Walk through a high-altitude valley filled with rivers, flowers and fresh air.",
        22000,
        "6 days",
        "Nature",
        "download 1.jpg",
    ),
    (
        "nubra-valley",
        "Nubra Valley",
        "Ladakh",
        "Experience dramatic mountain passes, sand dunes and the quiet beauty of Ladakh.",
        26500,
        "7 days",
        "Adventure",
        "download 2.jpg",
    ),
    (
        "khajjiar",
        "Khajjiar",
        "Himachal Pradesh",
        "A green meadow getaway surrounded by cedar forests and Himalayan views.",
        15500,
        "4 days",
        "Nature",
        "download 3.jpg",
    ),
    (
        "shillong",
        "Shillong",
        "Meghalaya",
        "Discover waterfalls, cloud-covered hills and the relaxed rhythm of the East.",
        21000,
        "6 days",
        "Culture",
        "download 4.jpg",
    ),
    (
        "valley-of-flowers",
        "Valley of Flowers",
        "Uttarakhand",
        "A seasonal Himalayan trail painted with wildflowers and extraordinary landscapes.",
        17500,
        "5 days",
        "Adventure",
        "download 5.jpg",
    ),
    (
        "gurudongmar-lake",
        "Gurudongmar Lake",
        "Sikkim",
        "See one of India’s highest lakes framed by glaciers and snow-clad mountains.",
        24000,
        "6 days",
        "Adventure",
        "download 6.jpg",
    ),
    (
        "dudhsagar-falls",
        "Dudhsagar Falls",
        "Goa",
        "Pair a powerful four-tier waterfall with forest trails and a slower coastal stay.",
        13500,
        "4 days",
        "Nature",
        "download 7.jpg",
    ),
]


# Curated map anchors keep the app useful when external providers are disabled.
# They are intentionally separate from the editorial seed rows so future syncs
# can update provider metadata without replacing the local package catalogue.
DESTINATION_COORDINATES = {
    "kashmir": (34.0837, 74.7973, "Asia/Kolkata"),
    "yumthang-valley": (27.8456, 88.7350, "Asia/Kolkata"),
    "nubra-valley": (35.6000, 77.5000, "Asia/Kolkata"),
    "khajjiar": (32.5530, 76.0580, "Asia/Kolkata"),
    "shillong": (25.5788, 91.8933, "Asia/Kolkata"),
    "valley-of-flowers": (30.7280, 79.6050, "Asia/Kolkata"),
    "gurudongmar-lake": (28.0360, 88.7070, "Asia/Kolkata"),
    "dudhsagar-falls": (15.3144, 74.3140, "Asia/Kolkata"),
}


def get_db():
    """Return the request-scoped database connection."""

    db = _db_context.get()
    if db is None:
        database_url = _database_url_context.get()
        if database_url:
            db = PostgresConnection(database_url)
        else:
            database_path = _database_path_context.get()
            if not database_path:
                raise RuntimeError("Database path is not configured for this request")
            db = sqlite3.connect(database_path, check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
        _db_context.set(db)
    return db


def close_db(error=None):
    """Close the request-scoped connection."""

    db = _db_context.get()
    if db is not None:
        db.close()
        _db_context.set(None)


def read_provider_cache(cache_key, *, max_age_seconds):
    """Return a fresh cached provider payload, or ``None`` when unavailable."""

    row = get_db().execute(
        """
        SELECT payload
        FROM provider_cache
        WHERE cache_key = ?
          AND (strftime('%s', 'now') - strftime('%s', fetched_at)) <= ?
        """,
        (cache_key, max_age_seconds),
    ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["payload"])
    except json.JSONDecodeError:
        return None


def read_latest_provider_cache(cache_key):
    """Return the most recent cached payload, even when it is stale."""

    row = get_db().execute(
        "SELECT payload FROM provider_cache WHERE cache_key = ?",
        (cache_key,),
    ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["payload"])
    except json.JSONDecodeError:
        return None


def write_provider_cache(cache_key, provider, payload):
    """Persist a JSON-serializable provider payload for later fallback use."""

    get_db().execute(
        """
        INSERT INTO provider_cache (cache_key, provider, payload, fetched_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(cache_key) DO UPDATE SET
            provider = excluded.provider,
            payload = excluded.payload,
            fetched_at = excluded.fetched_at
        """,
        (cache_key, provider, json.dumps(payload, separators=(",", ":"))),
    )
    get_db().commit()


def clear_provider_cache(provider=None):
    """Delete cached provider responses, optionally limited to one provider."""

    if provider:
        cursor = get_db().execute("DELETE FROM provider_cache WHERE provider = ?", (provider,))
    else:
        cursor = get_db().execute("DELETE FROM provider_cache")
    get_db().commit()
    return cursor.rowcount


def prune_provider_cache(max_age_seconds):
    """Delete provider responses older than the supplied age."""

    cursor = get_db().execute(
        "DELETE FROM provider_cache WHERE (strftime('%s', 'now') - strftime('%s', fetched_at)) > ?",
        (max_age_seconds,),
    )
    get_db().commit()
    return cursor.rowcount


def init_db(database_path=None, database_url=None):
    """Create tables and seed destinations on first run."""

    if database_path:
        _database_path_context.set(database_path)
    if database_url:
        _database_url_context.set(database_url)
    db = get_db()
    schema_path = Path(__file__).with_name("schema.sql")
    schema = postgres_schema_sql() if getattr(db, "backend", "sqlite") == "postgres" else schema_path.read_text(encoding="utf-8")
    db.executescript(schema)

    _ensure_schema_compatibility()
    _record_schema_version()
    seed_destinations()


def _record_schema_version():
    get_db().execute(
        "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
        (CURRENT_SCHEMA_VERSION,),
    )
    get_db().commit()


def _ensure_schema_compatibility():
    """Apply additive changes to databases created by earlier app versions."""

    if getattr(get_db(), "backend", "sqlite") == "postgres":
        _ensure_postgres_payment_schema()
        _ensure_postgres_availability_schema()
        return

    destination_columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(destinations)").fetchall()
    }
    for name, definition in (
        ("latitude", "REAL"),
        ("longitude", "REAL"),
        ("timezone", "TEXT"),
        ("external_place_id", "TEXT"),
        ("data_source", "TEXT NOT NULL DEFAULT 'curated'"),
        ("last_synced_at", "TEXT"),
    ):
        if name not in destination_columns:
            get_db().execute(f"ALTER TABLE destinations ADD COLUMN {name} {definition}")
    get_db().execute(
        """
        CREATE TABLE IF NOT EXISTS provider_cache (
            cache_key TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            payload TEXT NOT NULL,
            fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    get_db().execute(
        """
        CREATE TABLE IF NOT EXISTS saved_trips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visitor_token TEXT NOT NULL,
            destination_id INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(visitor_token, destination_id),
            FOREIGN KEY (destination_id) REFERENCES destinations(id)
        )
        """
    )
    get_db().execute(
        """
        CREATE TABLE IF NOT EXISTS payment_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER NOT NULL,
            provider TEXT NOT NULL,
            provider_order_id TEXT UNIQUE,
            provider_payment_id TEXT UNIQUE,
            receipt TEXT UNIQUE NOT NULL,
            amount INTEGER NOT NULL CHECK(amount > 0),
            currency TEXT NOT NULL DEFAULT 'INR',
            status TEXT NOT NULL DEFAULT 'created',
            failure_reason TEXT,
            captured_at TEXT,
            refunded_amount INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            paid_at TEXT,
            FOREIGN KEY (booking_id) REFERENCES bookings(id)
        )
        """
    )
    get_db().execute(
        """
        CREATE TABLE IF NOT EXISTS payment_refunds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_order_id INTEGER NOT NULL,
            provider_refund_id TEXT UNIQUE,
            receipt TEXT UNIQUE NOT NULL,
            amount INTEGER NOT NULL CHECK(amount > 0),
            currency TEXT NOT NULL DEFAULT 'INR',
            status TEXT NOT NULL DEFAULT 'requested',
            reason TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (payment_order_id) REFERENCES payment_orders(id)
        )
        """
    )
    get_db().execute(
        """
        CREATE TABLE IF NOT EXISTS payment_webhook_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT UNIQUE NOT NULL,
            event_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    get_db().execute(
        """
        CREATE TABLE IF NOT EXISTS booking_availability (
            destination_id INTEGER NOT NULL,
            departure_date TEXT NOT NULL,
            capacity INTEGER NOT NULL CHECK(capacity > 0),
            reserved_travelers INTEGER NOT NULL DEFAULT 0 CHECK(reserved_travelers >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (destination_id, departure_date),
            FOREIGN KEY (destination_id) REFERENCES destinations(id)
        )
        """
    )
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_destinations_coordinates ON destinations(latitude, longitude)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_destinations_data_source ON destinations(data_source)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_provider_cache_provider ON provider_cache(provider)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_reviews_destination_approved_created ON destination_reviews(destination_id, approved, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_bookings_status_created ON bookings(status, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_contact_status_created ON contact_messages(status, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_saved_trips_visitor_created ON saved_trips(visitor_token, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_payment_orders_booking_created ON payment_orders(booking_id, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_payment_orders_provider_status ON payment_orders(provider, status)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_payment_refunds_payment_created ON payment_refunds(payment_order_id, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_payment_refunds_status_created ON payment_refunds(status, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_payment_webhook_events_type_created ON payment_webhook_events(event_type, created_at DESC)")
    get_db().execute("CREATE INDEX IF NOT EXISTS idx_booking_availability_date ON booking_availability(departure_date, destination_id)")
    get_db().commit()

    payment_columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(payment_orders)").fetchall()
    }
    for name, definition in (
        ("captured_at", "TEXT"),
        ("refunded_amount", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in payment_columns:
            get_db().execute(f"ALTER TABLE payment_orders ADD COLUMN {name} {definition}")
    get_db().commit()

    columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(bookings)").fetchall()
    }
    if "quoted_amount" not in columns:
        get_db().execute(
            "ALTER TABLE bookings ADD COLUMN quoted_amount INTEGER NOT NULL DEFAULT 0"
        )
        get_db().commit()
    columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(bookings)").fetchall()
    }
    if "idempotency_key" not in columns:
        get_db().execute("ALTER TABLE bookings ADD COLUMN idempotency_key TEXT")
        get_db().execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_idempotency ON bookings(idempotency_key)")
        get_db().commit()
    contact_columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(contact_messages)").fetchall()
    }
    if "idempotency_key" not in contact_columns:
        get_db().execute("ALTER TABLE contact_messages ADD COLUMN idempotency_key TEXT")
        get_db().execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_contact_idempotency ON contact_messages(idempotency_key)")
        get_db().commit()


def seed_destinations():
    """Insert the built-in destinations without duplicating existing rows."""

    db = get_db()
    db.executemany(
        """
        INSERT OR IGNORE INTO destinations
            (slug, name, state, description, price, duration, category, image)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        DESTINATIONS,
    )
    db.executemany(
        """
        UPDATE destinations
        SET latitude = ?, longitude = ?, timezone = ?, data_source = COALESCE(data_source, 'curated')
        WHERE slug = ?
        """,
        [(latitude, longitude, timezone, slug) for slug, (latitude, longitude, timezone) in DESTINATION_COORDINATES.items()],
    )
    db.commit()


def init_app(app):
    """Configure the database and initialize it for the FastAPI app."""

    database_path = app.config["DATABASE"]
    database_url = app.config.get("DATABASE_URL")
    _database_path_context.set(database_path)
    _database_url_context.set(database_url or None)
    init_db(database_path, database_url)
    close_db()
