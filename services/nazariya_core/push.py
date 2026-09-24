"""Web Push (VAPID). Subscriptions are anonymous: an endpoint + keys + topics like 'ac:UP-173'.

Security: the server POSTs to whatever endpoint a browser registered, so endpoints are restricted to the known
push services (SSRF guard) before they are ever stored.
"""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from .settings import get_settings

# Browser push services. Anything else is rejected at subscribe time.
PUSH_HOST_SUFFIXES = (
    "fcm.googleapis.com",            # Chrome, Edge (Chromium), Android
    "push.services.mozilla.com",     # Firefox
    "push.apple.com",                # Safari / iOS PWAs (web.push.apple.com)
    "notify.windows.com",            # legacy Edge
)

TOPIC_PREFIXES = ("ac:", "district:", "pc:", "state:")


def endpoint_allowed(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == s or host.endswith("." + s) for s in PUSH_HOST_SUFFIXES)


def valid_topics(topics: list[str]) -> list[str]:
    out = []
    for t in topics:
        t = t.strip()
        if t.startswith(TOPIC_PREFIXES) and 3 < len(t) <= 40 and t not in out:
            out.append(t)
    return out[:10]


@dataclass
class PushResult:
    ok: bool
    status: int | None
    gone: bool  # subscription expired/unsubscribed → delete it


def _send_blocking(sub: dict[str, Any], payload: dict[str, Any]) -> PushResult:
    from pywebpush import WebPushException, webpush  # optional heavy dep, imported lazily

    s = get_settings()
    try:
        resp = webpush(
            subscription_info={"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=s.vapid_private_key,
            vapid_claims={"sub": s.vapid_subject},
            ttl=12 * 3600,
            timeout=15,
        )
        return PushResult(ok=True, status=getattr(resp, "status_code", 201), gone=False)
    except WebPushException as e:
        status = e.response.status_code if e.response is not None else None
        return PushResult(ok=False, status=status, gone=status in (404, 410))


async def send(sub: dict[str, Any], payload: dict[str, Any]) -> PushResult:
    if not endpoint_allowed(sub["endpoint"]):
        return PushResult(ok=False, status=None, gone=True)
    return await asyncio.to_thread(_send_blocking, sub, payload)


def generate_vapid_keys() -> tuple[str, str]:
    """Returns (public_key, private_key), both base64url without padding.

    public = uncompressed P-256 point (the browser's applicationServerKey); private = raw 32-byte scalar.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_numbers().private_value.to_bytes(32, "big")
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    return b64(pub), b64(priv)
