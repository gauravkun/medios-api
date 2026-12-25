"""Typed application settings with Spring-style profiles (ADR-024).

`APP_ENV` picks the profile (default `development`). Values come from these sources; the first one that sets a
value wins:

1. real environment variables (a host's dashboard or shell)
2. `.env` at the repository root: gitignored, local overrides and secrets
3. `config/profiles/<APP_ENV>.env`: committed, non-secret defaults for that profile
4. `config/profiles/default.env`: committed, defaults shared by every profile
5. the defaults in this class

Importing this module reads nothing; `load_settings()` does.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple, Optional
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]  # repository root
MIN_SECRET_CHARS = 32
_PROFILE = re.compile(r"[a-z0-9_-]{1,32}")  # also keeps the profile name from escaping config/profiles/
_ALIASES = {"prod": "production", "dev": "development"}
_LOCALHOST_ONLY = r"http://localhost(:\d+)?|http://127\.0\.0\.1(:\d+)?"
Provider = Literal["anthropic", "medgemma"]
MEDGEMMA_IMAGE_TOKENS = (70, 140, 280, 560, 1120)  # the budgets the model was built for


def _csv(value: Any) -> Any:
    """`a,b, c` -> ['a', 'b', 'c']. Applied before validation because env values are plain strings."""
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


def _blank_to_none(value: Any) -> Any:
    return None if isinstance(value, str) and not value.strip() else value


class OidcSignIn(NamedTuple):
    """What the Anthropic SDK needs to exchange the host's identity token for short-lived access."""

    token_file: str  # rewritten by the host before the token expires, so it is read again for every exchange
    federation_rule_id: str
    organization_id: str
    service_account_id: Optional[str]
    workspace_id: Optional[str]


class Settings(BaseSettings):
    # hide_input_in_errors: a failed validation must never print the raw environment (database URL, API keys).
    model_config = SettingsConfigDict(env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True)

    app_env: str = "development"
    # Demo doctor, a hardcoded session token and sample patients: only the development profile turns it on,
    # and production ignores it (see `demo_seed_enabled`).
    seed_demo: bool = False
    auto_migrate: bool = True  # ADR-023: apply pending data migrations at startup

    mongo_url: SecretStr  # carries the database password
    db_name: str = Field(min_length=1)

    # Two ways to sign in to Anthropic; with neither, AI routes answer 503 (ADR-022). A key wins over OIDC.
    anthropic_api_key: Optional[SecretStr] = None
    # OIDC (docs/specs/anthropic-oidc.md): the names the SDK and Render use. Render sets the token file itself.
    anthropic_federation_rule_id: Optional[str] = None
    anthropic_organization_id: Optional[str] = None
    anthropic_service_account_id: Optional[str] = None
    anthropic_workspace_id: Optional[str] = None
    anthropic_identity_token_file: Optional[str] = None
    llm_model: str = "claude-haiku-5-5"  # written notes and everything without a model of its own below
    ocr_model: Optional[str] = None  # unset: same as llm_model
    llm_max_tokens: int = Field(8192, ge=1, le=64000)

    # Which provider reads each kind of document (ADR-032). MedGemma runs on any OpenAI-compatible server.
    vision_provider_prescription: Provider = "anthropic"
    vision_provider_lab_report: Provider = "anthropic"
    vision_provider_ecg: Provider = "anthropic"
    # The Claude model for each kind of document. A misread dose or ST segment costs more than the larger model.
    vision_model_prescription: str = Field("claude-sonnet-5-6", min_length=1)
    vision_model_lab_report: Optional[str] = None  # unset: same as llm_model
    vision_model_ecg: str = Field("claude-sonnet-5-6", min_length=1)
    notes_provider: Provider = "anthropic"  # who writes the clinical notes; medgemma uses the server below
    medgemma_base_url: Optional[str] = None  # up to and including /v1
    medgemma_api_key: Optional[SecretStr] = None
    medgemma_model: str = Field("google/medgemma-2-E4B-it", min_length=1)
    medgemma_timeout_seconds: float = Field(90, ge=1, le=600)
    medgemma_image_tokens: Optional[int] = None  # unset: not sent, because only vLLM knows the field

    google_client_id: Annotated[list[str], NoDecode] = []  # web, iOS and Android client ids
    admin_emails: Annotated[list[str], NoDecode] = []
    cors_origins: Annotated[list[str], NoDecode] = []
    cors_origin_regex: str = _LOCALHOST_ONLY

    signed_url_secret: Optional[SecretStr] = None
    signed_url_ttl_seconds: int = 120

    @field_validator("app_env", mode="before")
    @classmethod
    def _profile_name(cls, value: Any) -> str:
        name = (str(value) if value is not None else "").strip().lower() or "development"
        name = _ALIASES.get(name, name)
        if not _PROFILE.fullmatch(name):
            raise ValueError("APP_ENV may contain only a-z, 0-9, '-' and '_' (max 32)")
        return name

    @field_validator("google_client_id", "cors_origins", mode="before")
    @classmethod
    def _split(cls, value: Any) -> Any:
        return _csv(value)

    @field_validator("admin_emails", mode="before")
    @classmethod
    def _split_lower(cls, value: Any) -> Any:
        parts = _csv(value)
        return [p.lower() for p in parts] if isinstance(parts, list) else parts

    @field_validator(
        "anthropic_api_key",
        "anthropic_federation_rule_id",
        "anthropic_organization_id",
        "anthropic_service_account_id",
        "anthropic_workspace_id",
        "anthropic_identity_token_file",
        "signed_url_secret",
        "ocr_model",
        "vision_model_lab_report",
        "medgemma_base_url",
        "medgemma_api_key",
        "medgemma_image_tokens",
        mode="before",
    )
    @classmethod
    def _empty_is_unset(cls, value: Any) -> Any:
        return _blank_to_none(value)

    @field_validator("signed_url_ttl_seconds", mode="before")
    @classmethod
    def _clamp_ttl(cls, value: Any) -> int:
        try:
            return max(10, min(int(str(value).strip()), 900))
        except ValueError:
            return 120

    @model_validator(mode="after")
    def _secret_rules(self) -> Settings:
        secret = self.signed_url_secret
        if secret is not None:
            if len(secret.get_secret_value().strip()) < MIN_SECRET_CHARS:
                raise ValueError(f"SIGNED_URL_SECRET must be at least {MIN_SECRET_CHARS} characters")
        elif self.is_production:
            raise ValueError("SIGNED_URL_SECRET is required when APP_ENV=production")
        else:
            # Development: a random per-process key. Links stop working after a restart, which is fine for
            # links that live about two minutes.
            self.signed_url_secret = SecretStr(secrets.token_urlsafe(48))
        return self

    @model_validator(mode="after")
    def _medgemma_rules(self) -> Settings:
        if self.medgemma_image_tokens not in (None, *MEDGEMMA_IMAGE_TOKENS):
            raise ValueError(f"MEDGEMMA_IMAGE_TOKENS must be one of {MEDGEMMA_IMAGE_TOKENS}")
        providers = {f"VISION_PROVIDER_{task.upper()}": value for task, value in self.vision_providers.items()}
        providers["NOTES_PROVIDER"] = self.notes_provider
        used_by = ", ".join(name for name, value in providers.items() if value == "medgemma")
        if not used_by:
            return self
        self.medgemma_base_url = (self.medgemma_base_url or "").strip()
        url = urlsplit(self.medgemma_base_url)
        try:
            httpx.URL(self.medgemma_base_url)
        except httpx.InvalidURL as ex:  # else every reading would fail, and only then
            raise ValueError("MEDGEMMA_BASE_URL is not a valid address") from ex
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError(f"MEDGEMMA_BASE_URL (http or https) is required because {used_by} is medgemma")
        if self.is_production and url.scheme != "https":
            raise ValueError("MEDGEMMA_BASE_URL must use https when APP_ENV=production: it carries patient data")
        return self

    @property
    def anthropic_oidc(self) -> Optional[OidcSignIn]:
        file, rule, org = (
            self.anthropic_identity_token_file,
            self.anthropic_federation_rule_id,
            self.anthropic_organization_id,
        )
        if not (file and rule and org):
            return None
        return OidcSignIn(file, rule, org, self.anthropic_service_account_id, self.anthropic_workspace_id)

    @property
    def ai_problem(self) -> Optional[str]:
        """Why the AI cannot be used, for the startup log. None when a way to sign in is complete."""
        if self.anthropic_api_key or self.anthropic_oidc:
            return None
        if not self.anthropic_federation_rule_id:
            return "set ANTHROPIC_API_KEY, or ANTHROPIC_FEDERATION_RULE_ID and the other OIDC settings"
        needed = ("anthropic_organization_id", "anthropic_identity_token_file")
        missing = " and ".join(name.upper() for name in needed if not getattr(self, name))
        return f"the OIDC sign-in is incomplete, missing {missing}"

    @property
    def vision_providers(self) -> dict[str, Provider]:
        return {
            "prescription": self.vision_provider_prescription,
            "lab_report": self.vision_provider_lab_report,
            "ecg": self.vision_provider_ecg,
        }

    @property
    def vision_models(self) -> dict[str, str]:
        """The Claude model per task; not used for a task that MedGemma reads."""
        return {
            "prescription": self.vision_model_prescription,
            "lab_report": self.vision_model_lab_report or self.llm_model,
            "ecg": self.vision_model_ecg,
        }

    @property
    def notes_model(self) -> str:
        return self.medgemma_model if self.notes_provider == "medgemma" else self.llm_model

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def demo_seed_enabled(self) -> bool:
        return self.seed_demo and not self.is_production

    @property
    def effective_ocr_model(self) -> str:
        return self.ocr_model or self.llm_model

    @property
    def signed_url_key(self) -> bytes:
        if self.signed_url_secret is None:  # unreachable: _secret_rules always sets one
            raise RuntimeError("signed URL secret is not set")
        return self.signed_url_secret.get_secret_value().strip().encode()


def profile_name(root: Path = ROOT_DIR, environ: Optional[Mapping[str, str]] = None) -> str:
    """APP_ENV from the real environment, else from `.env`, else `development`."""
    import os

    source = os.environ if environ is None else environ
    raw = source.get("APP_ENV") or dotenv_values(root / ".env").get("APP_ENV") or ""
    return Settings._profile_name(raw)  # same normalisation and validation as the field


def profile_files(root: Path = ROOT_DIR, environ: Optional[Mapping[str, str]] = None) -> tuple[Path, ...]:
    """Lowest priority first: later files override earlier ones."""
    profiles = root / "config" / "profiles"
    return (profiles / "default.env", profiles / f"{profile_name(root, environ)}.env", root / ".env")


def load_settings(root: Path = ROOT_DIR, environ: Optional[Mapping[str, str]] = None) -> Settings:
    return Settings(_env_file=profile_files(root, environ))  # type: ignore[call-arg]
