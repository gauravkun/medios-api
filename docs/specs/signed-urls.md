# Spec: short-lived signed URLs (replace `?token=` auth)
Owner (Design): — · Date: 2026-12-16 · Status: Approved by owner (request in chat)

## Goal / user flow
The full session token must never appear in a URL (logs, browser history, referrers). Today `get_current_user` accepts `?token=<session_token>` on **every** route. Only two routes need to work from a plain link (image `src`, PDF tab/download):
`GET /api/files/{aid}` and `GET /api/documents/{did}/pdf`.

New flow: the client calls an authenticated endpoint (Bearer header) to obtain a link that is valid for about two minutes and works for exactly one resource, then opens that link.

## Endpoints & payloads
| Method, path | Auth | Request | Response | Errors |
|---|---|---|---|---|
| `POST /api/files/{aid}/link` | Bearer | none | `200 {"url": "/api/signed/files/{aid}?uid=..&exp=..&sig=..", "expires_at": "<ISO 8601 UTC>", "expires_in": <seconds>}` | 401 not signed in; 404 "File not found" (same ownership rules as download) |
| `POST /api/documents/{did}/pdf-link` | Bearer | none | same shape, url under `/api/signed/documents/{did}/pdf` | 401; 404 "Document not found" |
| `GET /api/signed/files/{aid}` | signature | query `uid`, `exp`, `sig` | file bytes, `Cache-Control: private, no-store`, `Referrer-Policy: no-referrer` | 401 "This link has expired or is not valid. Please request a new one."; 404 as above |
| `GET /api/signed/documents/{did}/pdf` | signature | same | PDF bytes, same headers | same |

`url` is relative to the API origin and already includes `/api`. The client prepends its base URL.

## Accessibility notes (WCAG 2.2, API-side duties)
- The expiry message is plain language and says what to do next (request a new link). Expiry is also exposed as `expires_at`/`expires_in` so the client can warn before it happens (WCAG 2.2.1).
- File downloads keep their `Content-Type`; the PDF keeps `Content-Disposition: inline` with the document title.

## PHI / clinical-safety impact
- A link grants read access to one file or PDF for at most 15 minutes (default 2). The signature binds resource kind, resource id, user id and expiry; changing any of them invalidates it.
- Ownership is re-checked on every signed download (same rules as the Bearer routes: owner, not deleted, linked patient/encounter still owned). A deleted file or a transferred patient stops working even with a valid signature.
- Audit events (`file_downloaded`, `document_exported`) are still written, attributed to the signing user.
- URLs contain the opaque user id (`user_…`) and no patient data.

## Acceptance criteria (testable)
1. Link creation requires a Bearer token and the same ownership as the download; another user gets 404.
2. A valid link returns the resource; the same link after expiry returns 401.
3. Changing `aid`, `uid`, `exp` or `sig`, or using a file link on the PDF route (kind swap), returns 401.
4. A signature made with another secret is rejected; comparison is constant time.
5. `?token=<session_token>` no longer authenticates when `APP_ENV=production` (default) and is allowed only with `ALLOW_QUERY_TOKEN=1` (default on in development, logged as deprecated without the token value).
6. In production the app refuses to start without `SIGNED_URL_SECRET` (at least 32 characters).
7. Unit tests cover the signing module; integration tests cover the endpoints.

## Design (Architect)
- **Module:** `clinical/signed_urls.py` — pure functions `sign`, `build_query`, `verify` (HMAC-SHA256, `hmac.compare_digest`, base64url, upper bound on `exp`). No I/O, unit-testable.
- **Config:** `clinical/runtime_config.py` — `SIGNED_URL_SECRET` (required in production, ≥32 chars; dev falls back to a random per-process secret, so dev links die on restart, which is fine for a 2-minute link), `SIGNED_URL_TTL_SECONDS` (default 120, clamped 10–900), `ALLOW_QUERY_TOKEN`.
- **Routes:** `server.py` keeps the existing handlers; the bodies move into shared helpers (`_file_response`, `_pdf_response`) used by both the Bearer route and the signed route, so ownership rules cannot drift apart.
- **No new storage:** stateless HMAC means no revocation list; the short TTL is the control. Multi-worker safe because the secret is shared through the environment.
- **Threat model:** replay within the TTL (accepted: 2 minutes, one resource, no-store); secret leak (rotate `SIGNED_URL_SECRET`, all links die; sessions unaffected); token in logs (the session token no longer travels in URLs); enumeration (uniform 401/404 messages); timing (constant-time compare).
- **Frontend migration (`medios-app`):** replace `…?token=` URLs with a call to the link endpoint, then open `url`. While migrating, set `ALLOW_QUERY_TOKEN=1`; then remove the flag (tracked in `TODO.md`).
- **Decision record:** ADR-015.

## QA report (QA)
Verified 2026-12-16: 34 new unit tests (signing, expiry, tamper, secret/TTL/flag settings) and 9 new integration tests passed against a live API and Mongo, including a real PDF downloaded with no auth header. Production-mode run: startup fails without `SIGNED_URL_SECRET`; `?token=` returns 401 while the Bearer header returns 200; link download 200; tampered signature 401. Legacy PDF-related integration files match the pre-change baseline. Not covered: file downloads through real object storage (storage proxy unavailable here), and the `medios-app` migration.
