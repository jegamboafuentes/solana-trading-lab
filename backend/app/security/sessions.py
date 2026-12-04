"""HMAC session tokens for the dashboard administrator."""

import base64
import hashlib
import hmac
import json
import time


def issue_token(secret: str, ttl_hours: int) -> str:
    payload = {"sub": "admin", "exp": int(time.time()) + ttl_hours * 3600}
    body = _encode(payload)
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def verify_token(secret: str, token: str) -> bool:
    if not secret or token.count(".") != 1:
        return False
    body, signature = token.split(".", 1)
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return False
    try:
        payload = json.loads(_decode(body))
    except (json.JSONDecodeError, ValueError):
        return False
    exp = payload.get("exp")
    return payload.get("sub") == "admin" and isinstance(exp, int) and exp >= int(time.time())


def _encode(payload: dict) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(body: str) -> str:
    padding = "=" * (-len(body) % 4)
    return base64.urlsafe_b64decode(body + padding).decode()
