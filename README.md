# MediOS API

FastAPI + MongoDB API (served under `/api`). The Expo frontend lives in the separate `medios-app` repo.

## Setup (uv)
```
uv sync
# create .env with MONGO_URL, DB_NAME, ADMIN_EMAILS, ANTHROPIC_API_KEY (optional: CORS_ORIGINS and the AI settings below)
```

## Run
```
uv run uvicorn server:app --reload --port 8001
```
Point the frontend at it with `EXPO_PUBLIC_BACKEND_URL=http://localhost:8001`.
For the web build, add the frontend origin to `CORS_ORIGINS` in `.env`.

## Tests
```
uv run pytest tests/<file> -n 0
```
Tests hit a running backend (`EXPO_PUBLIC_BACKEND_URL=http://localhost:8001`). Some need reviewer tokens/data from the original preview DB. AI tests use the demo account, so start that backend with
`AI_ALLOW_DEMO=1`; they make real, billed AI calls.

These need no key and cost nothing (the last two need MongoDB running):
```
uv run pytest tests/test_ai_client.py tests/test_file_store.py tests/test_ai_features.py -n 0
```

## AI features
Written notes use Claude Haiku. ECGs, prescription photos, guideline extraction and scanned pages use Claude Sonnet.
Everything else works without a key; AI features then answer "AI is not set up on this server".

1. Create a key at https://platform.claude.com and add it to `.env` as `ANTHROPIC_API_KEY=...`. Never commit it. Set a
   monthly spend limit in the Console.
2. Check it: `uv run python check_ai.py`

| Setting | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Needed for every Claude feature |
| `AI_NOTES_MODEL` | `claude-haiku-5-5` (`medgemma2` when a notes server is set) | Written notes |
| `AI_CLINICAL_MODEL` | `claude-sonnet-5-6` | ECGs, prescriptions, guidelines, scanned pages |
| `AI_NOTES_BASE_URL` | none | Send notes to your own model server instead of Claude |
| `AI_NOTES_API_KEY` | none | Only if that server needs one |
| `AI_ALLOW_DEMO` | off | Let the demo account use AI. Its login token is public in this code, so keep it off on real servers |
| `EMERGENT_LLM_KEY` | none | Only to read files uploaded before storage moved to MongoDB |

### Limits per user
30 text requests and 10 photo reads per minute, 3 guideline jobs per minute, 120 scanned guideline pages per hour (at most
40 per document). They are counted in memory, so they reset on restart and apply to each server process separately.

### Moving notes to MedGemma
Any server that speaks the OpenAI-style `/v1/chat/completions` format works (Ollama, llama.cpp, vLLM 0.18 or newer).
With Ollama on the same machine, run `ollama pull medgemma2:e4b` (the small version) and add to `.env`:
```
AI_NOTES_BASE_URL=http://localhost:11434/v1
AI_NOTES_MODEL=medgemma2:e4b
```
Restart, then run `check_ai.py` again. To go back to Claude, remove both lines.

- Give the model a context window of at least 16,000 tokens, or long histories can be cut without warning. For Ollama, set
  `OLLAMA_CONTEXT_LENGTH=16384` where Ollama itself runs, not in this `.env`.
- As a guide to speed, the small version (6.6 GB on Ollama) wrote a short note in about 14 seconds on a 4-core server without a
  graphics card. Longer notes take longer; anything over 3 minutes is reported as an error.
- ECGs and photos stay on Claude: Google has not evaluated MedGemma 2 on ECGs.

## Uploaded files
Photos and documents are stored in MongoDB (`files.files` and `files.chunks`), so back up the database to back them up.

`requirements-freeze-original.txt` is the old full pip freeze, kept for reference only.
