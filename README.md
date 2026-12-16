# MediOS API

FastAPI + MongoDB API (served under `/api`). The Expo frontend lives in the separate `medios-app` repo.

## Setup (uv)
```
uv sync
# create .env with MONGO_URL, DB_NAME, ADMIN_EMAILS (optional: EMERGENT_LLM_KEY, CORS_ORIGINS)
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
ECG reading and knowledge-ingest OCR need `emergentintegrations` (not on public PyPI, so it is not in the lockfile) plus `EMERGENT_LLM_KEY`. Install it from Emergent's package index with `uv pip install emergentintegrations --extra-index-url <index>`.

`requirements-freeze-original.txt` is the old full pip freeze, kept for reference only.
