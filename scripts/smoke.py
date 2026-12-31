"""Run a small post-deployment smoke test against a running Roamly service."""

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def fetch(url, expected_status=200):
    try:
        with urlopen(Request(url, headers={"User-Agent": "roamly-smoke/1.0"}), timeout=8) as response:
            if response.status != expected_status:
                raise SystemExit(f"{url}: expected {expected_status}, got {response.status}")
            return response.read()
    except (HTTPError, URLError) as error:
        raise SystemExit(f"{url}: {error}") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    fetch(f"{base_url}/")
    health = json.loads(fetch(f"{base_url}/health/ready"))
    if health.get("status") != "ok" or health.get("database") != "ok":
        raise SystemExit(f"health check returned {health}")
    metadata = json.loads(fetch(f"{base_url}/api/v2/meta"))
    if metadata.get("api_version") != "v2":
        raise SystemExit(f"unexpected API metadata: {metadata}")
    print(f"Roamly smoke test passed for {base_url}")


if __name__ == "__main__":
    main()
