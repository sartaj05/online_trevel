import json
import logging
import unittest

from travel_app.observability import JSONFormatter


class ObservabilityTestCase(unittest.TestCase):
    def test_json_formatter_keeps_request_fields_structured(self):
        record = logging.LogRecord(
            "roamly", logging.INFO, __file__, 1, "request.completed", (), None
        )
        record.request_id = "abc123"
        record.status_code = 200
        record.duration_ms = 12.5
        payload = json.loads(JSONFormatter().format(record))
        self.assertEqual(payload["message"], "request.completed")
        self.assertEqual(payload["request_id"], "abc123")
        self.assertEqual(payload["status_code"], 200)
        self.assertEqual(payload["duration_ms"], 12.5)
