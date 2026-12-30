"""SQLite helpers and initial destination data."""

import sqlite3

from flask import current_app, g

CURRENT_SCHEMA_VERSION = 2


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


def get_db():
    """Return the request-scoped SQLite connection."""

    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    """Close the request-scoped connection."""

    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create tables and seed destinations on first run."""

    db = get_db()
    with current_app.open_resource("schema.sql") as schema_file:
        db.executescript(schema_file.read().decode("utf-8"))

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
    db.commit()


def init_app(app):
    """Register database lifecycle hooks with the Flask app."""

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()
