"""Monitor Roamly readiness and optionally notify a generic webhook."""

import argparse
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def fetch_health(base_url, timeout=8):
    url = f"{base_url.rstrip('/')}/health/ready"
    try:
        with urlopen(Request(url, headers={"User-Agent": "roamly-monitor/1.0"}), timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"health returned HTTP {response.status}")
            payload = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, ValueError) as error:
        raise RuntimeError(str(error)) from error
    if payload.get("status") != "ok" or payload.get("database") != "ok":
        raise RuntimeError(f"unhealthy response: {payload}")
    return payload


def send_alert(webhook_url, base_url, status, message, timeout=8):
    if not webhook_url:
        return
    payload = json.dumps({"service": "roamly", "url": base_url, "status": status, "message": message}).encode()
    request = Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "roamly-monitor/1.0"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        if response.status >= 300:
            raise RuntimeError(f"alert webhook returned HTTP {response.status}")


def monitor_once(base_url, webhook_url=""):
    try:
        health = fetch_health(base_url)
    except RuntimeError as error:
        message = str(error)
        if webhook_url:
            send_alert(webhook_url, base_url, "down", message)
        print(f"Roamly monitor failed: {message}")
        return False
    print(f"Roamly monitor passed: {base_url} ({health.get('uptime_seconds', 0)}s uptime)")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--watch", action="store_true", help="keep polling instead of running once")
    parser.add_argument("--interval-seconds", type=float, default=60)
    parser.add_argument("--failure-threshold", type=int, default=2)
    parser.add_argument("--alert-webhook", default=os.environ.get("ROAMLY_ALERT_WEBHOOK_URL", ""))
    args = parser.parse_args()
    if args.interval_seconds <= 0 or args.failure_threshold < 1:
        raise SystemExit("interval-seconds must be positive and failure-threshold must be at least 1")

    if not args.watch:
        raise SystemExit(0 if monitor_once(args.base_url, args.alert_webhook) else 1)

    failures = 0
    alert_sent = False
    while True:
        try:
            health = fetch_health(args.base_url)
            print(f"Roamly monitor passed: {args.base_url} ({health.get('uptime_seconds', 0)}s uptime)")
            if alert_sent and args.alert_webhook:
                send_alert(args.alert_webhook, args.base_url, "recovered", "readiness check recovered")
            failures = 0
            alert_sent = False
        except RuntimeError as error:
            failures += 1
            print(f"Roamly monitor failed ({failures}/{args.failure_threshold}): {error}")
            if failures >= args.failure_threshold and args.alert_webhook and not alert_sent:
                send_alert(args.alert_webhook, args.base_url, "down", str(error))
                alert_sent = True
        time.sleep(args.interval_seconds)


if __name__ == "__main__":
    main()
