"""Small standard-library HTTP client for external provider adapters."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ProviderHTTPError(RuntimeError):
    """Raised when an external provider cannot return a JSON response."""


def fetch_json(url, *, headers=None, payload=None, timeout=5.0):
    """Fetch JSON without exposing provider credentials in exceptions."""

    request_headers = {
        "Accept": "application/json",
        "User-Agent": "Roamly/3.1 travel demo",
        **(headers or {}),
    }
    body = None
    method = "GET"
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
        method = "POST"
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status >= 400:
                raise ProviderHTTPError(f"provider returned HTTP {status}")
            raw = response.read().decode("utf-8")
    except HTTPError as exc:
        raise ProviderHTTPError(f"provider returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError, UnicodeDecodeError) as exc:
        raise ProviderHTTPError("provider request failed") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProviderHTTPError("provider returned invalid JSON") from exc
