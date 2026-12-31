"""Create a consistent SQLite backup for a Roamly deployment."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="instance/travel.sqlite3")
    parser.add_argument("--output", default="backups")
    args = parser.parse_args()

    source = Path(args.database)
    if not source.exists():
        raise SystemExit(f"Database not found: {source}")
    destination_dir = Path(args.output)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = destination_dir / f"travel-{stamp}.sqlite3"

    with sqlite3.connect(source) as source_db, sqlite3.connect(destination) as backup_db:
        source_db.backup(backup_db)
    print(destination)


if __name__ == "__main__":
    main()
