"""Process-wide settings read from the environment (12-factor). Importing this module loads `.env` once.

Required: MONGO_URL, DB_NAME (the app refuses to import without them). Everything else is optional; see
`.env.example` and `MEMORY.md` for the full list.
"""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from app.core import runtime_config

ROOT_DIR = Path(__file__).resolve().parents[2]  # repository root
load_dotenv(ROOT_DIR / ".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("medios")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
EMERGENT_AUTH_BASE = "https://demobackend.emergentagent.com/auth/v1/env"

# Admin whitelist comes ONLY from configuration (ADMIN_EMAILS env var, comma-separated).
# Whitelisted emails get role=admin on login and can open the admin dashboard.
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
if not ADMIN_EMAILS:
    logger.warning("ADMIN_EMAILS not configured — only users with role=admin have admin access")

# Object storage (Emergent integration proxy)
STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
APP_NAME = "medios"

# Signed download links replace putting the session token in a URL (docs/specs/signed-urls.md, ADR-015).
SIGNED_URL_SECRET = runtime_config.signed_url_secret()  # raises at startup in production if unset
SIGNED_URL_TTL = runtime_config.signed_url_ttl()
SIGNED_LINK_INVALID = "This link has expired or is not valid. Please request a new one."

# Request-size limit for JSON clinical APIs (file upload has its own 15 MB limit).
MAX_CLINICAL_BODY = 256 * 1024

# CORS: browsers may call the API only from the MediOS preview/published web app. Native apps send no
# Origin header and are unaffected. Override with CORS_ORIGINS (comma list) and/or CORS_ORIGIN_REGEX.
CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
CORS_ORIGIN_REGEX = os.environ.get(
    "CORS_ORIGIN_REGEX",
    r"https://([a-z0-9-]+\.)*(emergentagent\.com|emergent\.host|emergentcf\.cloud)"
    r"|http://localhost(:\d+)?|http://127\.0\.0\.1(:\d+)?",
)
