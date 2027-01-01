"""Server-side Cloudflare Turnstile verification for public forms."""

import json
from urllib.request import Request, urlopen


def verify_turnstile(config, token, remote_ip=""):
    if not config.get("TURNSTILE_ENABLED"):
        return True
    token = str(token or "").strip()
    secret_key = str(config.get("TURNSTILE_SECRET_KEY") or "").strip()
    if not token or not secret_key:
        return False
    payload = {"secret": secret_key, "response": token}
    if remote_ip:
        payload["remoteip"] = remote_ip
    request = Request(
        config.get("TURNSTILE_VERIFY_URL", "https://challenges.cloudflare.com/turnstile/v0/siteverify"),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "roamly-turnstile/1.0"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=float(config.get("TURNSTILE_TIMEOUT_SECONDS", 5))) as response:
            result = json.loads(response.read())
    except Exception:
        return False
    return bool(result.get("success"))


def allow_public_form(config, honeypot, token, remote_ip=""):
    if str(honeypot or "").strip():
        return False
    return verify_turnstile(config, token, remote_ip)
