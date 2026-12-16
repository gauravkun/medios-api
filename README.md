# MediOS API

FastAPI + MongoDB API (served under `/api`). The Expo frontend lives in the separate `medios-app` repo.

## Setup (uv)
```
uv sync
# create .env with MONGO_URL, DB_NAME, ADMIN_EMAILS (optional: ANTHROPIC_API_KEY, GOOGLE_CLIENT_ID, CORS_ORIGINS)
```

## Run
```
uv run uvicorn app.main:app --reload --port 8001
```
Point the frontend at it with `EXPO_PUBLIC_BACKEND_URL=http://localhost:8001`.
For the web build, add the frontend origin to `CORS_ORIGINS` in `.env`.

## Tests
```
uv run pytest tests/integration/<file> -n 0
```
Tests hit a running backend (`EXPO_PUBLIC_BACKEND_URL=http://localhost:8001`). Some need reviewer tokens/data from the original preview DB.

## AI features (optional)
Document drafting, ECG reading, medication extraction and knowledge-ingest OCR call the Anthropic API: set `ANTHROPIC_API_KEY` (models via `LLM_MODEL` / `OCR_MODEL`). Without a key those routes answer 503 and everything else works. Sign-in needs `GOOGLE_CLIENT_ID` (comma list of OAuth client ids). Use synthetic patient data only until the compliance decision in ADR-022 is made.

`requirements-freeze-original.txt` is the old full pip freeze, kept for reference only.
