"""Runtime environment switches (12-factor: behaviour that differs per environment comes from env vars).

`APP_ENV=production` turns off everything that exists only for demos and QA. The default is
`development`, so a local `uvicorn server:app` keeps working with demo data.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Mapping

_FALSE = {"0", "false", "no", "off"}


def app_env(env: Mapping[str, str] | None = None) -> str:
    source = os.environ if env is None else env
    return (source.get("APP_ENV") or "development").strip().lower()


def is_production(env: Mapping[str, str] | None = None) -> bool:
    return app_env(env) in {"production", "prod"}


def demo_seed_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Demo doctor, hardcoded session token and sample patients: never in production."""
    source = os.environ if env is None else env
    if is_production(source):
        return False
    return (source.get("SEED_DEMO") or "1").strip().lower() not in _FALSE


MIN_SECRET_CHARS = 32


def signed_url_secret(env: Mapping[str, str] | None = None) -> bytes:
    """Key for signed download links. Required (>= 32 chars) in production; call once at startup.

    In development an unset key becomes a random per-process key: links stop working after a
    restart, which is fine for links that live for about two minutes.
    """
    source = os.environ if env is None else env
    value = (source.get("SIGNED_URL_SECRET") or "").strip()
    if value:
        if len(value) < MIN_SECRET_CHARS:
            raise RuntimeError(f"SIGNED_URL_SECRET must be at least {MIN_SECRET_CHARS} characters")
        return value.encode()
    if is_production(source):
        raise RuntimeError("SIGNED_URL_SECRET is required when APP_ENV=production")
    return secrets.token_bytes(32)


def signed_url_ttl(env: Mapping[str, str] | None = None) -> int:
    """Lifetime of a signed link in seconds: default 120, clamped to 10..900."""
    source = os.environ if env is None else env
    try:
        value = int((source.get("SIGNED_URL_TTL_SECONDS") or "120").strip())
    except ValueError:
        value = 120
    return max(10, min(value, 900))


def allow_query_token(env: Mapping[str, str] | None = None) -> bool:
    """Legacy `?token=<session token>` auth. Deprecated: off in production unless explicitly enabled."""
    source = os.environ if env is None else env
    flag = (source.get("ALLOW_QUERY_TOKEN") or "").strip().lower()
    if flag:
        return flag not in _FALSE
    return not is_production(source)
