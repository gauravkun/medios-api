# MediOS API

FastAPI + MongoDB API (served under `/api`). The Expo frontend lives in the separate `medios-app` repo.

## Setup (uv)
```
uv sync
# create .env with MONGO_URL, DB_NAME, ADMIN_EMAILS (optional: ANTHROPIC_API_KEY, GOOGLE_CLIENT_ID, CORS_ORIGINS); see .env.example
```

## Configuration profiles
`APP_ENV` (default `development`) selects `config/profiles/<APP_ENV>.env`. Priority, highest first: real environment variables, your gitignored `.env`, the profile file, `config/profiles/default.env`, defaults in code. Profile files are committed and hold non-secret defaults only; keep secrets in `.env` locally and in the host's environment in production. `APP_ENV=production` requires `SIGNED_URL_SECRET` (32+ characters).

## Run
```
uv run uvicorn app.main:app --reload --port 8001
```

Indexes and seed data are recorded migrations (`app/core/migrate.py`). A first run against a new database takes a few minutes; later starts skip them. Run them by hand with `uv run python -m app.core.migrate` (`--status` to inspect), or set `AUTO_MIGRATE=0` to make startup only warn about pending ones.
Point the frontend at it with `EXPO_PUBLIC_BACKEND_URL=http://localhost:8001`.
For the web build, add the frontend origin to `CORS_ORIGINS` in `.env`.

## Tests
```
uv run pytest tests/integration/<file> -n 0
```
Tests hit a running backend (`EXPO_PUBLIC_BACKEND_URL=http://localhost:8001`). Some need reviewer tokens/data from the original preview DB.

## AI features (optional)
Document drafting, ECG reading, prescription and lab report reading and knowledge-ingest OCR call the Anthropic API: set `ANTHROPIC_API_KEY`, or sign in with OIDC and store no key (`docs/specs/anthropic-oidc.md`). Without either, those routes answer 503 and everything else works; the exception is ECG reading, which saves the tracing marked as not analysed. Prescriptions, lab reports and ECGs can each be read by MedGemma instead, on any OpenAI-compatible server: set `VISION_PROVIDER_PRESCRIPTION`, `VISION_PROVIDER_LAB_REPORT` or `VISION_PROVIDER_ECG` to `medgemma` and give `MEDGEMMA_BASE_URL` (ADR-032, `.env.example`). Written notes can move there too with `NOTES_PROVIDER=medgemma`. Every reading is a draft for the doctor to confirm. Sign-in needs `GOOGLE_CLIENT_ID` (comma list of OAuth client ids). Use synthetic patient data only until the compliance decision in ADR-022 is made.

| Work | Model by default | Setting |
|---|---|---|
| Written notes and history summaries | Claude Haiku 5.5 | `LLM_MODEL`, or `NOTES_PROVIDER=medgemma` |
| ECG reading and comparing two ECGs | Claude Sonnet 5.6 | `VISION_MODEL_ECG` |
| Prescription photos | Claude Sonnet 5.6 | `VISION_MODEL_PRESCRIPTION` |
| Lab report photos | same as `LLM_MODEL` | `VISION_MODEL_LAB_REPORT` |
| Scanned guideline pages | same as `LLM_MODEL` | `OCR_MODEL` |

`requirements-freeze-original.txt` is the old full pip freeze, kept for reference only.
