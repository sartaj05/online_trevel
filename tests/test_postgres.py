import unittest

from travel_app.db import _translate_postgres_sql, postgres_schema_sql


class PostgreSQLCompatibilityTestCase(unittest.TestCase):
    def test_sql_translation_handles_placeholders_ignore_and_timestamps(self):
        translated, returning = _translate_postgres_sql(
            "INSERT OR IGNORE INTO review_votes (review_id, voter_token) VALUES (?, ?)"
        )
        self.assertEqual(
            translated,
            "INSERT INTO review_votes (review_id, voter_token) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        )
        self.assertFalse(returning)

        translated, returning = _translate_postgres_sql(
            "INSERT INTO bookings (email) VALUES (?)"
        )
        self.assertEqual(translated, "INSERT INTO bookings (email) VALUES (%s) RETURNING id")
        self.assertTrue(returning)

        translated, _ = _translate_postgres_sql(
            "SELECT * FROM provider_cache WHERE (strftime('%s', 'now') - strftime('%s', fetched_at)) > ?"
        )
        self.assertIn("EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - fetched_at::timestamp))", translated)
        self.assertIn("> %s", translated)

    def test_postgres_schema_replaces_sqlite_autoincrement(self):
        schema = postgres_schema_sql()
        self.assertIn("BIGSERIAL PRIMARY KEY", schema)
        self.assertNotIn("AUTOINCREMENT", schema)
        self.assertIn("DEFAULT CURRENT_TIMESTAMP::text", schema)

