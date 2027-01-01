"""Cached current-news service with conservative safety-signal detection."""

from dataclasses import asdict
import hashlib
import re

from ..db import read_latest_provider_cache, read_provider_cache, write_provider_cache
from .http_client import ProviderHTTPError
from .news import GDELTNewsClient


RESTRICTED_SIGNALS = (
    ("curfew", re.compile(r"\bcurfew\b", re.IGNORECASE)),
    ("evacuation", re.compile(r"\bevacuati(?:on|ng|ed)\b", re.IGNORECASE)),
    ("entry restriction", re.compile(r"\b(?:entry|access|travel)\s+(?:is\s+)?(?:restricted|prohibited|banned)\b", re.IGNORECASE)),
    ("area closure", re.compile(r"\b(?:area|road|route|park|site|border)\s+(?:is\s+)?closed\b|\bclosure\b", re.IGNORECASE)),
    ("travel ban", re.compile(r"\btravel\s+ban\b|\bban\s+on\s+travel\b", re.IGNORECASE)),
    ("red alert", re.compile(r"\bred\s+alert\b", re.IGNORECASE)),
    ("danger zone", re.compile(r"\bdanger(?:ous)?\s+zone\b", re.IGNORECASE)),
    ("security threat", re.compile(r"\bsecurity\s+(?:threat|risk)\b", re.IGNORECASE)),
    ("landslide", re.compile(r"\blandslide(?:s)?\b", re.IGNORECASE)),
    ("flooding", re.compile(r"\bflood(?:ing|ed|s)?\b", re.IGNORECASE)),
    ("earthquake", re.compile(r"\bearthquake\b|\bseismic\b", re.IGNORECASE)),
    ("wildfire", re.compile(r"\bwildfire\b|\bforest fire\b", re.IGNORECASE)),
    ("cyclone", re.compile(r"\bcyclone\b|\bhurricane\b|\btyphoon\b", re.IGNORECASE)),
)

CAUTION_SIGNALS = (
    ("travel advisory", re.compile(r"\btravel\s+advis(?:ory|ories)\b|\badvis(?:ory|ories)\b", re.IGNORECASE)),
    ("weather warning", re.compile(r"\b(?:weather|rain|snow|storm|flood)\s+warning\b|\bwarning\s+issued\b", re.IGNORECASE)),
    ("road disruption", re.compile(r"\broad\s+(?:blocked|disrupted|damaged)\b|\btraffic\s+disruption\b", re.IGNORECASE)),
    ("protest or strike", re.compile(r"\bprotest(?:s)?\b|\bstrike\b|\bunrest\b", re.IGNORECASE)),
    ("outbreak", re.compile(r"\boutbreak\b|\bepidemic\b", re.IGNORECASE)),
    ("heavy snowfall", re.compile(r"\bheavy\s+snow(?:fall)?\b|\bsnowfall\s+disrupt", re.IGNORECASE)),
)


def classify_safety_signals(articles):
    """Return a conservative status based on words in recent headlines/snippets."""

    text = " ".join(
        f"{article.get('title', '')} {article.get('summary') or ''}" for article in articles
    )
    restricted = [label for label, pattern in RESTRICTED_SIGNALS if pattern.search(text)]
    caution = [label for label, pattern in CAUTION_SIGNALS if pattern.search(text)]
    signals = list(dict.fromkeys(restricted + caution))
    if restricted:
        return (
            "restricted",
            "Potential restriction or hazard reported",
            "Recent headlines contain restriction or hazard signals. Verify with local authorities before travelling.",
            signals,
        )
    if caution:
        return (
            "caution",
            "Use extra care before travelling",
            "Recent headlines contain caution signals. Check current local guidance before travelling.",
            signals,
        )
    if articles:
        return (
            "clear",
            "No restriction signal found",
            "No restriction signal was found in the recent headlines checked. This is not official travel advice.",
            [],
        )
    return (
        "unknown",
        "Current safety news unavailable",
        "No current news signal is available for this place. Check official local guidance before travelling.",
        [],
    )


class NewsService:
    def __init__(
        self,
        *,
        enabled=True,
        base_url="https://api.gdeltproject.org/api/v2/doc/doc",
        timeout=5.0,
        cache_ttl=1800,
        timespan_days=7,
        max_records=6,
        client=None,
    ):
        self.enabled = bool(enabled)
        self.cache_ttl = cache_ttl
        self.timespan_days = timespan_days
        self.max_records = max_records
        self.client = client or GDELTNewsClient(base_url=base_url, timeout=timeout)

    def _empty(self, *, destination, query, configured=None):
        status, label, notice, signals = classify_safety_signals(())
        return {
            "destination": destination,
            "query": query,
            "provider": self.client.provider_name,
            "configured": self.enabled if configured is None else configured,
            "cached": False,
            "stale": False,
            "safety_status": status,
            "safety_label": label,
            "safety_notice": notice,
            "signals": signals,
            "items": [],
        }

    def get_destination_news(self, destination):
        query = " ".join(part for part in (destination["name"], destination["state"]) if part).strip()
        return self._get(query=query, cache_key=f"news:{destination['slug']}", destination=destination["name"])

    def search(self, query):
        normalized_query = " ".join(str(query).split())[:120]
        cache_key = "news-search:" + hashlib.sha256(normalized_query.lower().encode("utf-8")).hexdigest()
        return self._get(query=normalized_query, cache_key=cache_key, destination=normalized_query)

    def _get(self, *, query, cache_key, destination):
        empty = self._empty(destination=destination, query=query, configured=self.enabled)
        if not self.enabled or not query:
            empty["configured"] = False if not self.enabled else True
            return empty
        cached = read_provider_cache(cache_key, max_age_seconds=self.cache_ttl)
        if cached is not None:
            cached["cached"] = True
            return cached
        try:
            articles = self.client.search(
                query,
                timespan_days=self.timespan_days,
                max_records=self.max_records,
            )
        except ProviderHTTPError:
            stale = read_latest_provider_cache(cache_key)
            if stale is not None:
                stale["cached"] = True
                stale["stale"] = True
                return stale
            return empty
        items = [asdict(article) for article in articles]
        status, label, notice, signals = classify_safety_signals(items)
        payload = {
            "destination": destination,
            "query": query,
            "provider": self.client.provider_name,
            "configured": True,
            "cached": False,
            "stale": False,
            "safety_status": status,
            "safety_label": label,
            "safety_notice": notice,
            "signals": signals,
            "items": items,
        }
        write_provider_cache(cache_key, self.client.provider_name, payload)
        return payload
