"""GDELT-backed current-news client for destination safety context."""

from datetime import datetime, timezone
from urllib.parse import urlencode

from .http_client import fetch_json
from .models import NewsArticle


def _normalise_published_at(value):
    """Convert GDELT's compact timestamp to an ISO-8601 string."""

    raw = str(value or "").strip()
    if len(raw) >= 15 and raw[8] == "T":
        try:
            parsed = datetime.strptime(raw[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
            return parsed.isoformat()
        except ValueError:
            pass
    return raw


class GDELTNewsClient:
    """Small adapter for the public GDELT DOC article-list endpoint."""

    provider_name = "gdelt"

    def __init__(self, *, base_url, timeout=5.0):
        self.base_url = base_url
        self.timeout = timeout

    def search(self, query, *, timespan_days=7, max_records=6):
        normalized_query = " ".join(str(query).split())
        params = urlencode(
            {
                "query": f'"{normalized_query}"',
                "mode": "artlist",
                "maxrecords": max(1, min(int(max_records), 50)),
                "timespan": f"{max(1, min(int(timespan_days), 30))}d",
                "sort": "datedesc",
                "format": "json",
            }
        )
        payload = fetch_json(f"{self.base_url}?{params}", timeout=self.timeout)
        articles = []
        for item in payload.get("articles", []) or ():
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if not title or not url or not url.startswith(("http://", "https://")):
                continue
            source = str(item.get("domain") or item.get("sourcecountry") or "GDELT").strip()
            articles.append(
                NewsArticle(
                    provider=self.provider_name,
                    external_id=url,
                    title=title,
                    source=source or "GDELT",
                    url=url,
                    published_at=_normalise_published_at(item.get("seendate")),
                    summary=str(item.get("snippet") or "").strip() or None,
                )
            )
        return tuple(articles)
