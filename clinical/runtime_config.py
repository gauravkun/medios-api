"""Runtime environment switches (12-factor: behaviour that differs per environment comes from env vars).

`APP_ENV=production` turns off everything that exists only for demos and QA. The default is
`development`, so a local `uvicorn server:app` keeps working with demo data.
"""

from __future__ import annotations

import os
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
