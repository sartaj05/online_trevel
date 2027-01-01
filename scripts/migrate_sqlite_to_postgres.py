"""Migrate a Roamly SQLite database into an empty PostgreSQL database."""

import argparse
import os
from pathlib import Path
import sqlite3
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from travel_app.db import PostgresConnection, postgres_schema_sql


TABLES = (
    "destinations",
    "bookings",
    "contact_messages",
    "newsletter_subscribers",
    "destination_reviews",
    "booking_cancellations",
    "payment_orders",
    "review_votes",
    "review_reports",
    "saved_trips",
    "provider_cache",
    "audit_logs",
    "schema_migrations",
)
SERIAL_TABLES = (
    "destinations",
    "bookings",
    "contact_messages",
    "newsletter_subscribers",
    "destination_reviews",
    "booking_cancellations",
    "payment_orders",
    "review_votes",
    "review_reports",
    "saved_trips",
    "audit_logs",
)


def _existing_sqlite_tables(source):
    rows = source.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row[0] for row in rows}


def _target_must_be_empty(target):
    for table in TABLES:
        count = target.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"]
        if count:
            raise RuntimeError(
                f"Target PostgreSQL table '{table}' is not empty; use a new database or clear it before migrating"
            )


def _reset_sequences(target):
    for table in SERIAL_TABLES:
        target.execute(
            f"""
            SELECT setval(
                pg_get_serial_sequence('{table}', 'id'),
                COALESCE(MAX(id), 1),
                MAX(id) IS NOT NULL
            )
            FROM {table}
            """
        ).fetchone()


def migrate(source_path, database_url):
    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    target = PostgresConnection(database_url)
    try:
        target.executescript(postgres_schema_sql())
        target.commit()
        _target_must_be_empty(target)
        source_tables = _existing_sqlite_tables(source)
        migrated = {}
        for table in TABLES:
            if table not in source_tables:
                migrated[table] = 0
                continue
            rows = source.execute(f"SELECT * FROM {table}").fetchall()
            if not rows:
                migrated[table] = 0
                continue
            columns = list(rows[0].keys())
            identifiers = ", ".join(f'"{column}"' for column in columns)
            placeholders = ", ".join("?" for _ in columns)
            statement = f"INSERT INTO {table} ({identifiers}) VALUES ({placeholders})"
            for row in rows:
                target.execute(statement, tuple(row[column] for column in columns)).close()
            migrated[table] = len(rows)
        _reset_sequences(target)
        target.commit()
        return migrated
    finally:
        source.close()
        target.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", default="instance/travel.sqlite3", help="SQLite database to read")
    parser.add_argument(
        "--postgres-url",
        default=os.environ.get("ROAMLY_DATABASE_URL", ""),
        help="PostgreSQL connection URL; defaults to ROAMLY_DATABASE_URL",
    )
    args = parser.parse_args()
    if not Path(args.sqlite).is_file():
        parser.error(f"SQLite database not found: {args.sqlite}")
    if not args.postgres_url:
        parser.error("Provide --postgres-url or set ROAMLY_DATABASE_URL")
    counts = migrate(args.sqlite, args.postgres_url)
    print("Migration completed:")
    for table, count in counts.items():
        print(f"  {table}: {count}")


if __name__ == "__main__":
    main()
