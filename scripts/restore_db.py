"""Verify a SQLite backup and optionally restore it atomically."""

import argparse
import os
from pathlib import Path
import sqlite3
import tempfile

try:
    from .backup_db import sha256_file, verify_sqlite
except ImportError:
    from backup_db import sha256_file, verify_sqlite


def verify_checksum(backup):
    checksum_path = backup.with_suffix(backup.suffix + ".sha256")
    if not checksum_path.exists():
        return
    expected = checksum_path.read_text(encoding="ascii").split()[0]
    actual = sha256_file(backup)
    if expected != actual:
        raise RuntimeError(f"Checksum mismatch for {backup}")


def restore_database(backup_path, database_path, confirm=False, check_only=False):
    backup = Path(backup_path).resolve()
    target = Path(database_path).resolve()
    if not backup.exists():
        raise SystemExit(f"Backup not found: {backup}")
    if backup == target:
        raise ValueError("Backup and target database must be different files")
    verify_checksum(backup)
    verify_sqlite(backup)
    if check_only:
        return False
    if target.exists() and not confirm:
        raise RuntimeError(f"Refusing to overwrite {target}; pass --confirm to restore")

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_fd, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.restore-", dir=target.parent)
    os.close(temporary_fd)
    temporary = Path(temporary_name)
    temporary.unlink()
    try:
        source_db = sqlite3.connect(backup)
        target_db = sqlite3.connect(temporary)
        try:
            source_db.backup(target_db)
        finally:
            target_db.close()
            source_db.close()
        verify_sqlite(temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", required=True)
    parser.add_argument("--database", default="instance/travel.sqlite3")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--confirm", action="store_true", help="allow overwriting an existing target database")
    args = parser.parse_args()

    restored = restore_database(args.backup, args.database, confirm=args.confirm, check_only=args.check_only)
    print("Backup verified; no restore performed." if args.check_only else f"Restored {args.backup} to {args.database}.")
    if restored:
        verify_sqlite(Path(args.database))


if __name__ == "__main__":
    main()
