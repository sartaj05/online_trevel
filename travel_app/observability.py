"""Small dependency-free logging helpers for production operations."""

from datetime import datetime, timezone
import json
import logging


class JSONFormatter(logging.Formatter):
    """Render log records as one JSON object per line."""

    def format(self, record):
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in ("request_id", "method", "path", "status_code", "duration_ms"):
            value = getattr(record, name, None)
            if value is not None:
                payload[name] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(config):
    logger = logging.getLogger("roamly")
    level = getattr(logging, str(config.get("LOG_LEVEL", "INFO")).upper(), logging.INFO)
    logger.setLevel(level)
    logger.propagate = False
    formatter = JSONFormatter() if config.get("LOG_FORMAT") == "json" else logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    handler = next((item for item in logger.handlers if getattr(item, "_roamly_handler", False)), None)
    if handler is None:
        handler = logging.StreamHandler()
        handler._roamly_handler = True
        logger.addHandler(handler)
    handler.setLevel(level)
    handler.setFormatter(formatter)
    return logger
