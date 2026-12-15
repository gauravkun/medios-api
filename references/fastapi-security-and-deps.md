# FastAPI: Security, Dependencies, Testing, Routers, CORS

- Source: https://fastapi.tiangolo.com/tutorial/security/ ; https://fastapi.tiangolo.com/tutorial/dependencies/ ; https://fastapi.tiangolo.com/tutorial/testing/ ; https://fastapi.tiangolo.com/advanced/testing-dependencies/ ; https://fastapi.tiangolo.com/tutorial/bigger-applications/ ; https://fastapi.tiangolo.com/tutorial/cors/
- Retrieved: 2026-12-16
- Version: none of the pages state a FastAPI version (they track the latest release). The dependencies page says `Annotated` support arrived in 0.95.0 (use 0.95.1 or later). The repo pins 0.168.1 (see `pyproject.toml`), so re-check any behavior that matters against that release.

## Key points

Security
- `fastapi.security` provides standard building blocks. The security overview page itself shows no code; it explains the concepts and defers the bearer/JWT code to later tutorial pages (not fetched).
- OAuth2 does not define transport encryption, so serve over HTTPS.
- OpenAPI security scheme types: `apiKey` (query/header/cookie), `http` (bearer, basic, digest), `oauth2` (the password flow handles in-app login), `openIdConnect`. Bearer means an `Authorization: Bearer <token>` header.

Dependencies
- A dependency is a plain function (`def` or `async def`) injected with `Depends(fn)`; pass the function, do not call it.
- Dependencies may have sub-dependencies, forming a tree (the page's example: current_user -> active_user -> admin_user).
- Store `Annotated[T, Depends(fn)]` in a type alias to avoid repetition.
- Parameters declared by dependencies show up in the OpenAPI schema.
- The page does not cover `yield` dependencies or decorator-level dependencies (separate pages, not fetched).

Testing
- `TestClient` comes from Starlette (built on HTTPX; install `httpx`). Tests are ordinary sync `def` functions without `await`.
- Request bodies must be JSON-serializable: use `json=`, `headers=`, `cookies=`; use `jsonable_encoder` for Pydantic models.
- `app.dependency_overrides` is a dict mapping an original dependency to a replacement. Overrides skip the original and its sub-dependencies. Reset with `app.dependency_overrides = {}` after the test.
- Async tests are only linked ("Async Tests" in the advanced guide), not explained on the fetched page.

Routers
- `APIRouter` is a "mini FastAPI" accepting `prefix`, `tags`, `dependencies`, `responses`.
- Router-level `dependencies` run for every route in it, before decorator dependencies and parameter dependencies; they do not pass values to the handler. This is the page's suggested way to require auth on a whole group.
- `include_router(..., prefix=, tags=, dependencies=)` applies options without modifying the original router. Routers are live, not copied. Do not mutate `router.routes` directly.

CORS
- `CORSMiddleware` (FastAPI re-exports Starlette's) takes `allow_origins`, `allow_origin_regex`, `allow_methods` (default `['GET']`), `allow_headers` (default `[]`), `allow_credentials` (default `False`), `expose_headers`, `max_age` (default 600).
- A wildcard origin does not permit credentialed requests (cookies, Authorization header). With `allow_credentials=True`, origins, methods and headers must each be listed explicitly, not `['*']`.
- Preflight `OPTIONS` requests are answered directly by the middleware.

## Applies to medios-api

- Protect PHI routes with a router-level `dependencies=[Depends(get_current_user)]` on each `APIRouter` (or on `include_router`) so a new endpoint cannot be added unauthenticated by accident; keep explicit public routes (health, login) in a separate router.
- Bearer tokens are sent in the `Authorization` header, so CORS must list explicit origins (no `*`) and only the needed methods/headers; never combine `allow_credentials=True` with wildcards.
- Terminate TLS in front of the API; OAuth2/bearer tokens give no transport protection by themselves.
- In pytest, authenticate via `app.dependency_overrides[get_current_user]` and always clear it in a fixture teardown to avoid cross-test leakage, which matters under pytest-xdist.
- Use `Annotated[..., Depends(...)]` aliases (e.g. `CurrentUser`, `DbDep`) for consistency; supported since 0.95, so fine for the pinned version.
- `TestClient` is sync; for tests that call Motor directly, use an async test approach (see the advanced "Async Tests" page, not yet fetched) rather than mixing event loops.
