"""Run non-destructive launch checks against a running Roamly service."""

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request_url(url, expected_status=200, method="GET", body=None, headers=None, timeout=8):
    request_headers = {"User-Agent": "roamly-launch-smoke/1.0", **(headers or {})}
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.status
            payload = response.read()
            response_headers = response.headers
    except HTTPError as error:
        status = error.code
        payload = error.read()
        response_headers = error.headers
    except (URLError, TimeoutError) as error:
        raise SystemExit(f"{url}: {error}") from error
    expected_statuses = expected_status if isinstance(expected_status, (tuple, list, set)) else (expected_status,)
    if status not in expected_statuses:
        expected_label = "/".join(str(item) for item in expected_statuses)
        raise SystemExit(f"{url}: expected {expected_label}, got {status}")
    return payload, response_headers


def parse_json(payload, label):
    try:
        return json.loads(payload)
    except (TypeError, ValueError) as error:
        raise SystemExit(f"{label}: response was not valid JSON") from error


def validate_health(payload, expect_production=False, require_database=True):
    if payload.get("status") != "ok" or (require_database and payload.get("database") != "ok"):
        raise SystemExit(f"health check returned {payload}")
    if expect_production and payload.get("environment") != "production":
        raise SystemExit(f"expected production health, got {payload}")


def validate_metadata(payload):
    if payload.get("api_version") != "v2" or not payload.get("name"):
        raise SystemExit(f"unexpected API metadata: {payload}")


def validate_security_headers(headers, require_hsts=False):
    required = ("X-Content-Type-Options", "Content-Security-Policy", "X-Request-ID")
    missing = [name for name in required if not headers.get(name)]
    if missing:
        raise SystemExit(f"missing security headers: {', '.join(missing)}")
    if require_hsts and not headers.get("Strict-Transport-Security"):
        raise SystemExit("HTTPS response is missing Strict-Transport-Security")


def run_smoke(base_url, expect_production=False, admin_token="", timeout=8):
    base_url = base_url.rstrip("/")
    is_https = base_url.lower().startswith("https://")

    page_markers = {
        "/": b"Roamly",
        "/book": b"booking-form",
        "/contact": b"contact-form",
        "/privacy": b"Privacy",
        "/terms": b"Terms",
        "/cancellation-policy": b"Cancellation",
    }
    for path, marker in page_markers.items():
        payload, headers = request_url(f"{base_url}{path}", timeout=timeout)
        if marker not in payload:
            raise SystemExit(f"{path}: expected launch marker was not found")
        validate_security_headers(headers, require_hsts=is_https and expect_production)

    live_payload, live_headers = request_url(f"{base_url}/health/live", timeout=timeout)
    validate_health(parse_json(live_payload, "/health/live"), expect_production=expect_production, require_database=False)
    validate_security_headers(live_headers, require_hsts=is_https and expect_production)

    ready_payload, _ = request_url(f"{base_url}/health/ready", timeout=timeout)
    validate_health(parse_json(ready_payload, "/health/ready"), expect_production=expect_production)
    metadata_payload, _ = request_url(f"{base_url}/api/v2/meta", timeout=timeout)
    validate_metadata(parse_json(metadata_payload, "/api/v2/meta"))
    destinations_payload, _ = request_url(f"{base_url}/api/v2/destinations?limit=1", timeout=timeout)
    destinations = parse_json(destinations_payload, "/api/v2/destinations")
    if not destinations.get("items"):
        raise SystemExit("destination API returned no destinations")
    metrics_payload, _ = request_url(f"{base_url}/metrics", timeout=timeout)
    if b"roamly_requests_total" not in metrics_payload:
        raise SystemExit("metrics endpoint is missing roamly_requests_total")

    form_headers = {"Content-Type": "application/x-www-form-urlencoded"}
    request_url(
        f"{base_url}/book",
        expected_status=400,
        method="POST",
        body=b"full_name=smoke-test",
        headers=form_headers,
        timeout=timeout,
    )
    request_url(
        f"{base_url}/contact",
        expected_status=400,
        method="POST",
        body=b"full_name=smoke-test",
        headers=form_headers,
        timeout=timeout,
    )
    request_url(
        f"{base_url}/api/v2/contact",
        expected_status=422,
        method="POST",
        body=json.dumps({"full_name": "", "email": "invalid", "message": "x"}).encode(),
        headers={"Content-Type": "application/json"},
        timeout=timeout,
    )

    admin_headers = {"X-Admin-Token": admin_token} if admin_token else {}
    admin_status = 200 if admin_token else (401, 503)
    request_url(f"{base_url}/admin/bookings", expected_status=admin_status, headers=admin_headers, timeout=timeout)
    print(f"Roamly launch smoke test passed for {base_url}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--expect-production", action="store_true")
    parser.add_argument("--admin-token", default="")
    parser.add_argument("--timeout", type=float, default=8)
    args = parser.parse_args()
    if args.timeout <= 0:
        raise SystemExit("timeout must be positive")
    run_smoke(args.base_url, args.expect_production, args.admin_token, args.timeout)


if __name__ == "__main__":
    main()
