"""Short-lived signed download links (replaces putting the session token in a URL).

A link grants read access to ONE resource for a few minutes. The HMAC covers the resource kind,
the resource id, the user id and the expiry, so changing any of them invalidates the link.
Pure functions, no I/O: ownership is re-checked by the route that serves the link.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from urllib.parse import urlencode

KINDS = frozenset({"file", "document_pdf"})
MAX_TTL_SECONDS = 900


def _payload(kind: str, resource_id: str, user_id: str, exp: int) -> bytes:
    # Newline-separated: none of the fields can contain a newline (ids are uuids / user_xxxx).
    return f"{kind}\n{resource_id}\n{user_id}\n{exp}".encode()


def sign(secret: bytes, kind: str, resource_id: str, user_id: str, exp: int) -> str:
    mac = hmac.new(secret, _payload(kind, resource_id, user_id, exp), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def build_query(
    secret: bytes, kind: str, resource_id: str, user_id: str, ttl_seconds: int, now: float | None = None
) -> tuple[str, int]:
    """Return (query string, exp). `exp` is a Unix timestamp in seconds."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    ttl = max(1, min(int(ttl_seconds), MAX_TTL_SECONDS))
    exp = int(time.time() if now is None else now) + ttl
    sig = sign(secret, kind, resource_id, user_id, exp)
    return urlencode({"uid": user_id, "exp": exp, "sig": sig}), exp


def verify(
    secret: bytes, kind: str, resource_id: str, user_id: str, exp: int, sig: str, now: float | None = None
) -> bool:
    if kind not in KINDS or not user_id or not sig:
        return False
    current = int(time.time() if now is None else now)
    if exp <= current or exp - current > MAX_TTL_SECONDS:
        return False
    expected = sign(secret, kind, resource_id, user_id, exp)
    return hmac.compare_digest(expected.encode(), sig.encode())
