# Spec: remove Emergent (LLM, OCR, storage, login) for the pilot
Owner (Design): — · Date: 2026-12-16 · Status: Implemented 2026-12-16 (ADR-022). Owner decisions: Haiku for all AI calls; no migration from Emergent storage (files are re-uploaded); `medios-app` moves to Google sign-in before release

## Goal / user flow
`emergentintegrations` is not on public PyPI, so the AI routes return 500 outside Emergent's preview, CI cannot run them, and three more features depend on Emergent-hosted services. Replace all four seams with public, free-to-demo services and delete every Emergent reference. User-visible behaviour stays the same except the sign-in step (below).

| Seam | Now | After |
|---|---|---|
| LLM (`app/services/ai.py`) | `emergentintegrations` → Claude Sonnet 4.6 | `anthropic` SDK, model from `LLM_MODEL` (default Haiku for the pilot) |
| OCR (`make_ocr` in `knowledge_ingest.py`) | `emergentintegrations` → Gemini | `anthropic` SDK, model from `OCR_MODEL` (default Haiku) |
| Object storage (`app/services/storage.py`) | Emergent proxy over HTTP | GridFS in the existing MongoDB |
| Login (`POST /api/auth/session`) | Emergent OAuth `session_id` | Google ID token → same session model |

Flow after the change: the app signs the user in with Google, sends the Google **ID token** to `POST /api/auth/google`, and receives the same `{session_token, user}` as before. Every other route is untouched.

## Endpoints & payloads
| Method, path | Auth | Request | Response | Errors |
|---|---|---|---|---|
| `POST /api/auth/google` (replaces `/auth/session`) | none | `{"id_token": "<Google ID token>"}`, extra fields forbidden, length-capped | same body as the old `/auth/session` | 401 "Invalid Google sign-in"; 401 "Email not verified"; 503 "Sign-in is not configured" when `GOOGLE_CLIENT_ID` is unset |
| `POST /api/auth/session` | — | — | **Removed.** | 404 |
| All AI routes (HOPI, exam, discharge, ECG, medication extract, knowledge OCR) | unchanged | unchanged | unchanged | 503 "AI service is not configured" when `ANTHROPIC_API_KEY` is unset; 502 "AI service unavailable, try again" on provider errors; no provider text in `detail` |
| File and PDF routes | unchanged | unchanged | unchanged | storage failures keep today's "Upload failed" / not-found messages |

`SessionBody` is replaced by `GoogleSignInBody`. The session token, `user_sessions` collection, 7-day expiry and `get_current_user` do not change.

## Accessibility notes (WCAG 2.2, API-side duties)
- Every new error has a plain-language `detail` that says what to do next; no provider codes or stack traces reach the client.
- The sign-in error for an unverified email says to verify the address with Google and try again (WCAG 3.3.1/3.3.3 style guidance for the client to show).
- Unchanged: ISO 8601 dates, `401 "Session expired"` for expiry.

## PHI / clinical-safety impact
- Prompts, images and OCR pages go to Anthropic's API. The pilot uses **synthetic patients only**; real patient data waits for a separate compliance decision (out of scope, owner decision 2026-12-16). The existing `phi_guard` path for knowledge ingestion is unchanged.
- AI output stays a draft needing human review; prompts and the "no fabrication" behaviour are not edited. The model changes (see ADR-022), so the "no fabrication" integration tests are re-run and their results recorded.
- Uploaded files move into the application database (GridFS). Access still goes through the owner-checked routes and signed URLs (ADR-015); nothing becomes publicly addressable.
- The Google ID token is verified for signature, issuer, audience, expiry and `email_verified`. The session token is minted by us and never leaves the existing storage.
- Logs and audit `detail` carry IDs only; the ID token and API keys are never logged.

## Acceptance criteria (testable)
1. `emergentintegrations` appears nowhere: not in code, `pyproject.toml`, `uv.lock`, `.env.example`, CI, Docker or CORS defaults (`grep -ri emergent` over the tree returns only historic ADR text).
2. With `ANTHROPIC_API_KEY` unset the app starts, `/api/health` is OK, and AI routes return 503 with the message above, not 500.
3. `ai_generate` sends the configured model, system prompt, text and an optional image with the right `media_type` (PNG/JPEG detected from magic bytes; anything else is rejected before the call), and `max_tokens` from `LLM_MAX_TOKENS`.
4. OCR uses `OCR_MODEL` and returns the page text unchanged; the `[NO TEXT]` contract holds.
5. `put_object` then `get_object` round-trips bytes and content type for the same `path` strings already stored in `attachments.storage_path`; a missing path raises the same not-found behaviour the routes already handle.
6. `POST /api/auth/google` accepts a valid token for the configured client id and creates or reuses the user exactly as `/auth/session` did (admin whitelist, profile defaults, 7-day session). It rejects: bad signature, wrong audience, expired token, `email_verified: false`, and unknown extra fields.
7. `/api/auth/session` returns 404; OpenAPI snapshot is regenerated deliberately and the diff shows only the auth change.
8. Unit tests cover all of the above with fakes (no network, no keys). Integration AI tests run when `ANTHROPIC_API_KEY` is present and are skipped, not failed, otherwise.
9. `CORS_ORIGIN_REGEX` no longer defaults to Emergent domains (localhost only); production logs a warning when `CORS_ORIGINS` is unset.
10. `./tasks.ps1 check` is green.

## Design (Architect)
- **Config** (`app/core/config.py`, all env, all in `.env.example` and `MEMORY.md`): remove `EMERGENT_LLM_KEY`, `EMERGENT_AUTH_BASE`, `INTEGRATION_PROXY_URL`, `STORAGE_*`. Add `ANTHROPIC_API_KEY`, `LLM_MODEL`, `OCR_MODEL`, `LLM_MAX_TOKENS` (default 4096), `GOOGLE_CLIENT_ID` (comma list, so web, iOS and Android client ids all work).
- **LLM:** `app/services/ai.py` keeps its `ai_generate(system_message, prompt, image_b64=None, temperature=None)` signature, so the 10 call sites do not change. One module-level `AsyncAnthropic` client created lazily, with a timeout and the SDK's default retries. Provider exceptions map to the 502 / 503 messages above.
- **OCR:** `make_ocr(api_key)` becomes `make_ocr(client)` or reads the shared client; same `OCR_SYSTEM` prompt. `router.py` injects it when a key exists, as today.
- **Storage:** `app/services/storage.py` keeps `put_object(path, data, content_type) -> dict` and `get_object(path) -> (bytes, content_type)`. Backed by `gridfs.GridFS` on a **synchronous** `MongoClient` (same URL), because all callers already run them in a thread pool. File name is the existing path string. Return shape of `put_object` is kept (`{"path": ...}` plus size) after checking what callers read. GridFS indexes are created by the driver.
- **Login:** `app/api/routers/auth.py` verifies with `google-auth` (`id_token.verify_oauth2_token`, run in the thread pool because it fetches Google's keys). The user upsert and session insert move into one function in `app/services/` so the endpoint stays thin. Only `email_verified: true` is accepted.
- **Dependencies** (`uv add`, justified in ADR-022): `anthropic`, `google-auth`. Removed: nothing from the lockfile (Emergent was never in it); the private-index notes in the docs go.
- **Threat model (section 5):** SSRF: no user-supplied URLs reach outbound calls. Unsafe consumption: model output is still parsed and validated as untrusted. Resource consumption: `max_tokens` cap, existing per-user usage limits, and a spend limit set in the Anthropic Console. Auth: ID-token audience check prevents tokens minted for other apps. Prompt injection: documents remain untrusted, unchanged.
- **Rollout:** the frontend (`medios-app`) must call `/api/auth/google` in the same release; there is no compatibility period because the pilot has no production users. Hosting target for the demo is undecided (see ADR-022: Hugging Face Docker Spaces may now need a paid plan) and is handled in the deploy step; the API must read `PORT` from the environment so any host works.

## Out of scope
Real-patient compliance and regions; a per-user spend ledger; swapping the global `db` for a dependency (see `TODO.md`).

## Open questions for the owner
1. ~~Existing Emergent storage~~ Checked 2026-12-16: 15 files (8 public Indian government guideline PDFs, about 48 MB, and 7 ECG images, about 0.9 MB, all test or demo uploads). Owner decision (chat, 2026-12-16): **no file copy**, the owner re-uploads. (The file counts in this note were not produced or re-checked in the implementation session.) Re-upload the guideline PDFs; move the database itself (`mongodump` and `mongorestore` to Atlas), which keeps approval status and chunks. Old `storage_path` values stay unused, so re-processing or downloading those original files returns the existing not-found message until re-uploaded.
2. ~~Default models~~ Decided 2026-12-16: `claude-haiku-5-5` for text, ECG and OCR (owner: good enough for a pilot, switch via `LLM_MODEL` if results are poor). Confirm the id in the Anthropic Console before first run. The old code pinned `claude-sonnet-4-6`; ECG reading is the most likely place to need the larger model.
3. ~~Will `medios-app` change to Google sign-in?~~ Decided: yes, before release (the app is not live yet). The exact client ids are set in `GOOGLE_CLIENT_ID` once created.
