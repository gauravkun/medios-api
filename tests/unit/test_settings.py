"""Settings and profiles (ADR-024): precedence, validation, secrets handling. Hermetic: temp directories and a
scrubbed environment, so the developer's real .env never leaks into these tests."""

from types import SimpleNamespace

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from app.core import settings as st

pytestmark = pytest.mark.unit

KEYS = [
    "APP_ENV", "SEED_DEMO", "AUTO_MIGRATE", "MONGO_URL", "DB_NAME", "ANTHROPIC_API_KEY", "LLM_MODEL", "OCR_MODEL",
    "LLM_MAX_TOKENS", "GOOGLE_CLIENT_ID", "ADMIN_EMAILS", "CORS_ORIGINS", "CORS_ORIGIN_REGEX", "SIGNED_URL_SECRET",
    "SIGNED_URL_TTL_SECONDS", "VISION_PROVIDER_PRESCRIPTION", "VISION_PROVIDER_LAB_REPORT", "VISION_PROVIDER_ECG",
    "VISION_MODEL_PRESCRIPTION", "VISION_MODEL_LAB_REPORT", "VISION_MODEL_ECG", "NOTES_PROVIDER",
    "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID", "ANTHROPIC_SERVICE_ACCOUNT_ID",
    "ANTHROPIC_WORKSPACE_ID", "ANTHROPIC_IDENTITY_TOKEN_FILE",
    "MEDGEMMA_BASE_URL", "MEDGEMMA_API_KEY", "MEDGEMMA_MODEL", "MEDGEMMA_TIMEOUT_SECONDS", "MEDGEMMA_IMAGE_TOKENS",
]  # fmt: skip
LONG = "k" * 40


@pytest.fixture
def env(monkeypatch, tmp_path):
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("MONGO_URL", "mongodb://user:hunter2@host/")
    monkeypatch.setenv("DB_NAME", "db")
    profiles = tmp_path / "config" / "profiles"
    profiles.mkdir(parents=True)

    def write(name, text):
        (tmp_path / name if name == ".env" else profiles / name).write_text(text, encoding="utf-8")

    return SimpleNamespace(set=monkeypatch.setenv, write=write, load=lambda: st.load_settings(tmp_path))


# --- defaults and profiles -----------------------------------------------------------------------------------
def test_defaults(env):
    s = env.load()
    assert (s.app_env, s.seed_demo, s.auto_migrate, s.llm_max_tokens) == ("development", False, True, 8192)
    assert s.effective_ocr_model == s.llm_model and s.anthropic_api_key is None and s.signed_url_ttl_seconds == 120
    assert s.cors_origin_regex == st._LOCALHOST_ONLY


def test_dev_secret_is_random_per_load_and_long_enough(env):
    a, b = env.load().signed_url_key, env.load().signed_url_key
    assert a != b and len(a) >= 32


def test_precedence_env_beats_dotenv_beats_profile_beats_default(env):
    env.write("default.env", "LLM_MODEL=from-default\nLLM_MAX_TOKENS=100\nOCR_MODEL=ocr-default\n")
    env.write("development.env", "LLM_MODEL=from-profile\nLLM_MAX_TOKENS=200\n")
    assert (env.load().llm_model, env.load().llm_max_tokens, env.load().ocr_model) == (
        "from-profile",
        200,
        "ocr-default",
    )
    env.write(".env", "LLM_MODEL=from-dotenv\n")
    assert env.load().llm_model == "from-dotenv"
    env.set("LLM_MODEL", "from-env")
    assert env.load().llm_model == "from-env"


def test_profile_is_chosen_by_env_var_or_by_dotenv(env):
    env.set("SIGNED_URL_SECRET", LONG)
    env.write("production.env", "CORS_ORIGINS=https://app.example.test\n")
    env.write("development.env", "CORS_ORIGINS=http://localhost:1\n")
    assert env.load().cors_origins == ["http://localhost:1"]
    env.write(".env", "APP_ENV=production\n")
    assert env.load().app_env == "production" and env.load().cors_origins == ["https://app.example.test"]
    env.set("APP_ENV", "dev")  # the real environment wins over .env, and "dev" is an alias
    assert env.load().app_env == "development"


@pytest.mark.parametrize("name", ["../x", "a/b", "A B", "x" * 33])
def test_bad_profile_names_are_rejected(env, name):
    env.set("APP_ENV", name)
    with pytest.raises(ValueError):
        env.load()


@pytest.mark.parametrize(
    ("raw", "expected"), [("  Production ", "production"), ("PROD", "production"), ("", "development")]
)
def test_profile_name_normalised(env, raw, expected):
    env.set("SIGNED_URL_SECRET", LONG)
    env.set("APP_ENV", raw)
    assert env.load().app_env == expected


# --- validation ----------------------------------------------------------------------------------------------
def test_required_values(env, monkeypatch):
    monkeypatch.delenv("DB_NAME")
    with pytest.raises(ValidationError, match="db_name"):
        env.load()


def test_lists_are_split_trimmed_and_admins_lowercased(env):
    env.set("ADMIN_EMAILS", " A@X.com, b@y.com ,")
    env.set("CORS_ORIGINS", "http://a.test,http://b.test")
    env.set("GOOGLE_CLIENT_ID", "web-id, ios-id")
    s = env.load()
    assert s.admin_emails == ["a@x.com", "b@y.com"] and s.cors_origins == ["http://a.test", "http://b.test"]
    assert s.google_client_id == ["web-id", "ios-id"]


def test_empty_optional_values_mean_unset(env):
    env.set("ANTHROPIC_API_KEY", "  ")
    env.set("OCR_MODEL", "")
    env.set("ADMIN_EMAILS", "")
    s = env.load()
    assert s.anthropic_api_key is None and s.ocr_model is None and s.admin_emails == []


@pytest.mark.parametrize(("raw", "expected"), [("30", 30), ("1", 10), ("99999", 900), ("abc", 120)])
def test_ttl_is_clamped(env, raw, expected):
    env.set("SIGNED_URL_TTL_SECONDS", raw)
    assert env.load().signed_url_ttl_seconds == expected


@pytest.mark.parametrize("flag", ["0", "false", "no", "off"])
def test_auto_migrate_can_be_switched_off(env, flag):
    env.set("AUTO_MIGRATE", flag)
    assert env.load().auto_migrate is False


# --- demo data and secrets -----------------------------------------------------------------------------------
def test_demo_seed_is_opt_in_and_never_in_production(env):
    assert env.load().demo_seed_enabled is False
    env.set("SEED_DEMO", "1")
    assert env.load().demo_seed_enabled is True
    env.set("APP_ENV", "production")
    env.set("SIGNED_URL_SECRET", LONG)
    assert env.load().demo_seed_enabled is False


def test_signed_url_secret_rules(env):
    env.set("APP_ENV", "production")
    with pytest.raises(ValidationError, match="SIGNED_URL_SECRET is required"):
        env.load()
    env.set("SIGNED_URL_SECRET", "short")
    with pytest.raises(ValidationError, match="at least 32"):
        env.load()
    env.set("SIGNED_URL_SECRET", f"  {LONG}  ")
    assert env.load().signed_url_key == LONG.encode()


def test_secrets_never_appear_in_repr_or_errors(env):
    env.set("ANTHROPIC_API_KEY", "sk-secret-value")
    env.set("SIGNED_URL_SECRET", "x" * 10)
    with pytest.raises(ValidationError) as err:
        env.load()
    assert "hunter2" not in str(err.value) and "sk-secret-value" not in str(err.value)
    assert "input_value" not in str(err.value)  # raw environment is never echoed, whatever its length
    env.set("SIGNED_URL_SECRET", LONG)
    text = repr(env.load())
    assert "hunter2" not in text and "sk-secret-value" not in text and LONG not in text


# --- the committed profile files -----------------------------------------------------------------------------
def test_committed_profiles_hold_no_secrets_and_set_demo_data_correctly():
    forbidden = {"MONGO_URL", "ANTHROPIC_API_KEY", "SIGNED_URL_SECRET", "DB_NAME", "ADMIN_EMAILS", "GOOGLE_CLIENT_ID"}
    files = sorted((st.ROOT_DIR / "config" / "profiles").glob("*.env"))
    assert {f.stem for f in files} >= {"default", "development", "production"}
    for f in files:
        assert not forbidden & {k.upper() for k in dotenv_values(f)}, f.name
    assert dotenv_values(st.ROOT_DIR / "config" / "profiles" / "development.env")["SEED_DEMO"] == "1"
    assert dotenv_values(st.ROOT_DIR / "config" / "profiles" / "production.env")["SEED_DEMO"] == "0"


# --- document readers (ADR-032) ------------------------------------------------------------------------------
def test_reader_defaults_need_no_medgemma_settings(env):
    s = env.load()
    assert s.vision_providers == {"prescription": "anthropic", "lab_report": "anthropic", "ecg": "anthropic"}
    assert s.medgemma_model == "google/medgemma-2-E4B-it" and s.medgemma_image_tokens is None
    env.set("MEDGEMMA_BASE_URL", "")
    env.set("MEDGEMMA_IMAGE_TOKENS", "")
    assert env.load().medgemma_base_url is None


def test_medgemma_needs_a_url_and_the_message_names_the_task(env):
    env.set("VISION_PROVIDER_ECG", "medgemma")
    for url in (" ", "reader.test/v1", "ftp://reader.test"):
        env.set("MEDGEMMA_BASE_URL", url)
        with pytest.raises(ValidationError, match="MEDGEMMA_BASE_URL.*VISION_PROVIDER_ECG"):
            env.load()
    env.set("MEDGEMMA_BASE_URL", "http://127.0.0.1:8000/v1")
    env.set("MEDGEMMA_IMAGE_TOKENS", "1120")
    s = env.load()
    assert s.vision_providers["ecg"] == "medgemma" and s.vision_providers["prescription"] == "anthropic"
    assert s.medgemma_image_tokens == 1120


def test_a_pasted_medgemma_url_is_cleaned_or_refused_at_startup(env):
    env.set("VISION_PROVIDER_LAB_REPORT", "medgemma")
    env.set("MEDGEMMA_BASE_URL", "https://reader.test/v1\n")
    assert env.load().medgemma_base_url == "https://reader.test/v1"
    for url in ("https://reader.test:abc/v1", "https://rea\nder.test/v1"):
        env.set("MEDGEMMA_BASE_URL", url)
        with pytest.raises(ValidationError, match="not a valid address"):
            env.load()


def test_medgemma_must_use_https_in_production(env):
    env.set("APP_ENV", "production")
    env.set("SIGNED_URL_SECRET", LONG)
    env.set("VISION_PROVIDER_LAB_REPORT", "medgemma")
    env.set("MEDGEMMA_BASE_URL", "http://reader.test/v1")
    with pytest.raises(ValidationError, match="must use https"):
        env.load()
    env.set("MEDGEMMA_BASE_URL", "https://reader.test/v1")
    assert env.load().vision_providers["lab_report"] == "medgemma"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("VISION_PROVIDER_ECG", "other"),
        ("NOTES_PROVIDER", "other"),
        ("VISION_MODEL_ECG", ""),
        ("MEDGEMMA_IMAGE_TOKENS", "300"),
        ("MEDGEMMA_TIMEOUT_SECONDS", "0"),
    ],
)
def test_bad_reader_settings_stop_startup(env, key, value):
    env.set(key, value)
    with pytest.raises(ValidationError):
        env.load()


def test_medgemma_key_is_never_printed(env):
    env.set("MEDGEMMA_API_KEY", "reader-secret")
    assert "reader-secret" not in repr(env.load())


# --- which model does what -----------------------------------------------------------------------------------
def test_ecg_and_prescription_photos_have_their_own_model(env):
    s = env.load()
    assert s.llm_model == "claude-haiku-5-5"
    assert s.vision_models == {
        "prescription": "claude-sonnet-5-6",
        "lab_report": "claude-haiku-5-5",
        "ecg": "claude-sonnet-5-6",
    }
    env.set("LLM_MODEL", "text-model")  # changing the notes model must not change who reads an ECG
    env.set("VISION_MODEL_LAB_REPORT", " ")
    assert env.load().vision_models == {**s.vision_models, "lab_report": "text-model"}
    env.set("VISION_MODEL_LAB_REPORT", "lab-model")
    env.set("VISION_MODEL_ECG", "ecg-model")
    env.set("VISION_MODEL_PRESCRIPTION", "rx-model")
    assert env.load().vision_models == {"prescription": "rx-model", "lab_report": "lab-model", "ecg": "ecg-model"}


def test_notes_are_written_by_claude_unless_switched(env):
    s = env.load()
    assert (s.notes_provider, s.notes_model) == ("anthropic", s.llm_model)
    env.set("NOTES_PROVIDER", "medgemma")
    with pytest.raises(ValidationError, match="MEDGEMMA_BASE_URL.*NOTES_PROVIDER"):
        env.load()
    env.set("MEDGEMMA_BASE_URL", "http://127.0.0.1:11434/v1")
    env.set("MEDGEMMA_MODEL", "medgemma2:e4b")
    s = env.load()
    assert (s.notes_provider, s.notes_model) == ("medgemma", "medgemma2:e4b")
    assert set(s.vision_providers.values()) == {"anthropic"}  # photos stay where they were


def test_notes_must_not_travel_unencrypted_in_production(env):
    env.set("APP_ENV", "production")
    env.set("SIGNED_URL_SECRET", LONG)
    env.set("NOTES_PROVIDER", "medgemma")
    env.set("MEDGEMMA_BASE_URL", "http://notes.test/v1")
    with pytest.raises(ValidationError, match="must use https"):
        env.load()


# --- signing in to Anthropic without a stored key (docs/specs/anthropic-oidc.md) -------------------------------
OIDC = {
    "ANTHROPIC_FEDERATION_RULE_ID": "fdrl_1",
    "ANTHROPIC_ORGANIZATION_ID": "org-1",
    "ANTHROPIC_SERVICE_ACCOUNT_ID": "svac_1",
    "ANTHROPIC_WORKSPACE_ID": "wrkspc_1",
    "ANTHROPIC_IDENTITY_TOKEN_FILE": "/var/run/token",
}


def test_oidc_sign_in_needs_no_key(env):
    for name, value in OIDC.items():
        env.set(name, value)
    s = env.load()
    assert s.anthropic_oidc == st.OidcSignIn("/var/run/token", "fdrl_1", "org-1", "svac_1", "wrkspc_1")
    assert s.ai_problem is None


def test_the_service_account_and_workspace_are_optional(env):
    for name in ("ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID", "ANTHROPIC_IDENTITY_TOKEN_FILE"):
        env.set(name, OIDC[name])
    env.set("ANTHROPIC_WORKSPACE_ID", " ")
    assert env.load().anthropic_oidc == st.OidcSignIn("/var/run/token", "fdrl_1", "org-1", None, None)


@pytest.mark.parametrize("missing", ["ANTHROPIC_ORGANIZATION_ID", "ANTHROPIC_IDENTITY_TOKEN_FILE"])
def test_an_incomplete_oidc_sign_in_names_what_is_missing(env, missing):
    """The app still starts, because everything but the AI works; the log says what to add."""
    for name, value in OIDC.items():
        env.set(name, " " if name == missing else value)
    s = env.load()
    assert s.anthropic_oidc is None and missing in s.ai_problem
    assert not [name for name in OIDC if name != missing and name in s.ai_problem]


def test_no_key_and_no_oidc_says_so_and_a_key_alone_is_fine(env):
    assert "ANTHROPIC_API_KEY" in env.load().ai_problem
    env.set("ANTHROPIC_API_KEY", "sk-secret-value")
    assert env.load().ai_problem is None
