import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.backup_db import create_backup
from scripts.restore_db import restore_database


class BackupRestoreTestCase(unittest.TestCase):
    def test_backup_and_restore_verify_data_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.sqlite3"
            restored = root / "restored.sqlite3"
            backup_dir = root / "backups"
            database = sqlite3.connect(source)
            try:
                database.execute("CREATE TABLE bookings (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
                database.execute("INSERT INTO bookings (name) VALUES ('Aarav Sharma')")
                database.commit()
            finally:
                database.close()

            backup, digest = create_backup(source, backup_dir, retention_count=2)
            self.assertTrue(backup.exists())
            self.assertEqual(len(digest), 64)
            self.assertFalse(restore_database(backup, restored, check_only=True))
            self.assertTrue(restore_database(backup, restored))
            database = sqlite3.connect(restored)
            try:
                self.assertEqual(database.execute("SELECT name FROM bookings").fetchone()[0], "Aarav Sharma")
            finally:
                database.close()

    def test_restore_requires_confirmation_before_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.sqlite3"
            target = root / "target.sqlite3"
            database = sqlite3.connect(source)
            try:
                database.execute("CREATE TABLE values_table (value TEXT)")
                database.execute("INSERT INTO values_table VALUES ('new')")
                database.commit()
            finally:
                database.close()
            database = sqlite3.connect(target)
            try:
                database.execute("CREATE TABLE values_table (value TEXT)")
                database.execute("INSERT INTO values_table VALUES ('old')")
                database.commit()
            finally:
                database.close()
            backup, _ = create_backup(source, root / "backups")
            with self.assertRaises(RuntimeError):
                restore_database(backup, target)
