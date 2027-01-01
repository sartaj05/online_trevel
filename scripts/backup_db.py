"""Create, verify, and rotate consistent SQLite backups for Roamly."""

import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sqlite3


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sqlite(path):
    database = sqlite3.connect(path)
    try:
        result = database.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        database.close()
    if result != "ok":
        raise RuntimeError(f"SQLite integrity check failed for {path}: {result}")


def create_backup(database_path, output_path, retention_count=7):
    source = Path(database_path)
    if not source.exists():
        raise SystemExit(f"Database not found: {source}")
    if retention_count < 1:
        raise ValueError("retention_count must be at least 1")
    source = source.resolve()
    destination_dir = Path(output_path).resolve()
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = destination_dir / f"travel-{stamp}.sqlite3"
    temporary = destination.with_suffix(".tmp")

    try:
        source_db = sqlite3.connect(source)
        backup_db = sqlite3.connect(temporary)
        try:
            source_db.backup(backup_db)
        finally:
            backup_db.close()
            source_db.close()
        verify_sqlite(temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)

    digest = sha256_file(destination)
    checksum_path = destination.with_suffix(destination.suffix + ".sha256")
    checksum_path.write_text(f"{digest}  {destination.name}\n", encoding="ascii")

    backups = sorted(destination_dir.glob("travel-*.sqlite3"), key=lambda path: path.stat().st_mtime, reverse=True)
    for old_backup in backups[retention_count:]:
        old_backup.unlink()
        old_backup.with_suffix(old_backup.suffix + ".sha256").unlink(missing_ok=True)
    return destination, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="instance/travel.sqlite3")
    parser.add_argument("--output", default="backups")
    parser.add_argument("--retention-count", type=int, default=7)
    args = parser.parse_args()

    destination, digest = create_backup(args.database, args.output, args.retention_count)
    print(destination)
    print(f"sha256: {digest}")


if __name__ == "__main__":
    main()
