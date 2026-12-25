"""Process-wide settings. Values come from `app.core.settings.Settings` (typed and validated, with
Spring-style profiles, ADR-024); the module-level names below are what the rest of the code imports.

Required: MONGO_URL and DB_NAME (the app refuses to start without them). Everything else is optional; see
`.env.example`, `config/profiles/` and `MEMORY.md` for the full list.
"""

import logging

from app.core.settings import ROOT_DIR, load_settings

settings = load_settings()

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("medios")
logger.info("active profile: %s", settings.app_env)

APP_ENV = settings.app_env
IS_PRODUCTION = settings.is_production
DEMO_SEED_ENABLED = settings.demo_seed_enabled

MONGO_URL = settings.mongo_url.get_secret_value()
DB_NAME = settings.db_name

# AI provider (ADR-022). Models are env-driven so a weak result can be fixed
# by switching to a larger model without a code change. Neither a key nor OIDC -> AI routes answer 503.
ANTHROPIC_API_KEY = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
ANTHROPIC_OIDC = settings.anthropic_oidc
AI_CONFIGURED = settings.ai_problem is None
if AI_CONFIGURED:
    logger.info("Anthropic sign-in: %s", "API key" if ANTHROPIC_API_KEY else "OIDC")
else:
    logger.warning("AI service is not configured: %s", settings.ai_problem)
LLM_MODEL = settings.llm_model
OCR_MODEL = settings.effective_ocr_model
LLM_MAX_TOKENS = settings.llm_max_tokens

# Clinical notes: written by app/services/notes.py; NOTES_MODEL is stored with every note.
NOTES_PROVIDER = settings.notes_provider
NOTES_MODEL = settings.notes_model

# Document reading (ADR-032): task -> provider, and task -> Claude model. Used by app/services/vision.py.
VISION_PROVIDERS = settings.vision_providers
VISION_MODELS = settings.vision_models
MEDGEMMA_BASE_URL = (settings.medgemma_base_url or "").rstrip("/")
MEDGEMMA_API_KEY = settings.medgemma_api_key.get_secret_value() if settings.medgemma_api_key else None
MEDGEMMA_MODEL = settings.medgemma_model
MEDGEMMA_TIMEOUT_SECONDS = settings.medgemma_timeout_seconds
MEDGEMMA_IMAGE_TOKENS = settings.medgemma_image_tokens

# Google sign-in: client ids (web, iOS, Android) whose ID tokens we accept.
GOOGLE_CLIENT_IDS = settings.google_client_id

# Run pending data migrations at startup (ADR-023). AUTO_MIGRATE=0 only warns; apply them with
# `python -m app.core.migrate` instead (use that when the host has a short health-check timeout).
AUTO_MIGRATE = settings.auto_migrate

# Admin whitelist comes ONLY from configuration (ADMIN_EMAILS, comma-separated).
# Whitelisted emails get role=admin on login and can open the admin dashboard.
ADMIN_EMAILS = set(settings.admin_emails)
if not ADMIN_EMAILS:
    logger.warning("ADMIN_EMAILS not configured — only users with role=admin have admin access")

APP_NAME = "medios"

# Signed download links replace putting the session token in a URL (docs/specs/signed-urls.md, ADR-015).
SIGNED_URL_SECRET = settings.signed_url_key  # production refuses to start without a 32+ character key
SIGNED_URL_TTL = settings.signed_url_ttl_seconds
SIGNED_LINK_INVALID = "This link has expired or is not valid. Please request a new one."

# Request-size limit for JSON clinical APIs (file upload has its own 15 MB limit).
MAX_CLINICAL_BODY = 256 * 1024

# CORS: browsers may call the API only from origins in CORS_ORIGINS or matching CORS_ORIGIN_REGEX;
# the default allows localhost only. Native apps send no Origin header and are unaffected.
CORS_ORIGINS = settings.cors_origins
CORS_ORIGIN_REGEX = settings.cors_origin_regex
if IS_PRODUCTION and not CORS_ORIGINS:
    logger.warning("CORS_ORIGINS is not set in production - browser clients will be refused")

__all__ = ["ROOT_DIR", "settings", "logger"]
