# CLAUDE.md — Engineering rules for medios-api

Applies to every human and AI contributor. Claude Code loads this file automatically; there is no separate AGENTS.md (DECISIONS ADR-012). Read `MEMORY.md` (context), `DECISIONS.md` (why things are as they are), `WORKFLOWS.md` (how to do things) and `TODO.md` (your local, gitignored backlog; keep it current) first. Verified external sources live in `references/`; cite them instead of memory when a rule is disputed.

MediOS handles patient data. **Clinical safety and privacy outrank speed.** When a rule here conflicts with a deadline, the rule wins; record any exception in `DECISIONS.md`.

## 1. Commands (single source of truth: `tasks.ps1` / `Makefile`)

| Goal | Command |
|---|---|
| Install | `uv sync --locked` |
| Run | `uv run uvicorn app.main:app --reload --port 8001` |
| Lint + format check | `uv run ruff check . && uv run ruff format --check .` |
| Types | `uv run mypy` |
| Security | `uv run bandit -c pyproject.toml -r app server.py` and `uv run pip-audit` |
| Unit tests (no DB) | `uv run pytest tests/unit -m unit -n 0` |
| Integration tests (needs Mongo + running API) | `uv run pytest tests/integration -m integration -n 0` |
| Everything CI runs | `./tasks.ps1 check` |

A change is not done until `check` passes locally. Never edit `addopts` in `pytest.ini` (see its comment); use `-n 0` for serial runs.

## 2. Coding standards

- **Python 3.14.11** (pinned in `.python-version`; `requires-python = ">=3.14"` in `pyproject.toml`), `from __future__ import annotations` in new modules, full type hints on new/changed public functions. Formatter and linter: ruff (config in `pyproject.toml`). Line length 120.
- **Async everywhere on request paths.** No blocking I/O (requests, file reads, PyMuPDF, embeddings) in `async def` without `run_in_threadpool`/`asyncio.to_thread`.
- **Pydantic models for every request body.** No `Dict[str, Any]` bodies on new endpoints; validate length, enum and range. Reject unknown fields on clinical models (`extra="forbid"`).
- **Errors:** raise `HTTPException` with a stable, human-readable `detail`; never leak stack traces, query internals or PHI in messages. Don't swallow exceptions silently (`except: pass` is forbidden outside documented idempotent cases).
- **Logging:** structured, no PHI (names, DOB, MRN, free-text clinical content, tokens) in logs or audit `detail`. Use IDs only.
- **Config:** typed `Settings` (`app/core/settings.py`, pydantic-settings) fed only from the environment and from env files: real env vars > gitignored `.env` > `config/profiles/<APP_ENV>.env` > `config/profiles/default.env` > code defaults (12-factor, `references/twelve-factor.md`, ADR-024). Committed profile files hold non-secret defaults only. Never hardcode secrets, URLs or origins; add every new variable to `Settings`, `.env.example` and `MEMORY.md`.
- **Data access:** new clinical code goes through `ClinicalRepo` (`app/clinical/access.py`), never raw `db`. Every query is scoped by `owner_id` taken from the authenticated user, never from the client.
- **Dependencies:** pinned through `uv.lock`; add with `uv add`, justify in `DECISIONS.md`; `pip-audit` must be clean or the finding documented.
- **File size:** new modules < 400 lines; `server.py` is only a compatibility shim. Where code goes: routes in `app/api/routers/<area>.py` (register it in `app/api/router.py`), business logic in `app/services/`, request/response models in `app/schemas/`, settings in `app/core/config.py`, clinical engines and routers in `app/clinical/` (ADR-006, ADR-021).
- **Naming:** `snake_case` functions/modules, `PascalCase` classes, `UPPER_CASE` constants; endpoint paths are plural nouns under `/api`.
- **Comments:** explain *why* (clinical or security rationale), not *what*.
- **Tests:** every bug fix adds a regression test; every new endpoint has auth, authorization (other tenant's ID → 404/403), validation and happy-path tests.

## 3. Engineering rules

1. Small, reviewable changes; one concern per PR; conventional commit messages (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`, `sec:`).
2. No clinical reasoning is invented. Output that looks clinical must be deterministic from reviewed knowledge or clearly marked as AI-generated draft requiring human review (see `app/clinical/engines.py`, which raises `NotImplementedError` deliberately).
3. Migrations are additive and idempotent (`app/clinical/migrations.py` model). Never drop or rewrite production data in a migration. Index and seed changes are a NEW entry at the end of `MIGRATIONS` in `app/core/migrate.py` (ADR-023); never rename a shipped id.
4. Feature work follows Design → Architect → Develop → QA → Deploy (section 7). Skipping a gate needs a `DECISIONS.md` entry.
5. Lint/type debt is frozen, not ignored: `ruff` and `mypy` run in baseline mode; **new code must be clean**, and touching a file means leaving it no worse (see `WORKFLOWS.md`).
6. Secrets: never commit `.env`; `gitleaks`/pre-commit blocks it. If a secret leaks, rotate first, clean history second.
7. Don't mock the database in integration tests — they run against a real throwaway Mongo.

## 3a. Code navigation & context rules

- **Always query `code-review-graph` MCP tools first** before using `Grep`, `Glob`, or `Read` to explore the codebase, trace function callers/callees, or check refactoring blast radius.
- Only read full `.py` files after narrowing down the exact symbols and line ranges via the graph.
- The graph can be stale or incomplete (empty results may mean "not indexed"); when it disagrees with the source, the source wins. Rebuild with `code-review-graph update` after large changes.

## 4. SOLID, applied to this codebase

| Principle | Rule here |
|---|---|
| **S**ingle responsibility | One router/module per bounded area (`encounter_api`, `guideline_api`, `knowledge_api`). Route handlers stay thin: logic goes to `app/services/`. Pure logic (`guideline_logic`, `pulse_bp`) stays free of I/O so it is unit-testable. |
| **O**pen/closed | Add behaviour via new engines/routers/templates (`gm_templates`, `engines`) registered at composition time, not by editing conditionals in shared handlers. |
| **L**iskov | Anything implementing an engine interface (`app/clinical/engines.py`) honours its contract and exceptions; no subclass narrows accepted input silently. |
| **I**nterface segregation | Routers receive only what they need (`get_current_user`, `is_admin`, `ai_generate`, a `ClinicalRepo`) — not the whole module namespace or raw `db`. Keep interfaces small `Protocol`s. |
| **D**ependency inversion | Depend on abstractions injected at the composition root (`app/api/router.py`, `app/main.py`): AI provider (`ai_generate`), object storage (`put_object`/`get_object`), repo. Business logic must not import `os.environ` or vendor SDKs directly. |

Source: R. C. Martin's SOLID principles — **not yet verified** (the official page could not be fetched; see `references/README.md`).

## 5. Security — OWASP baseline

Targets: **OWASP ASVS Level 2** for the whole API and **Level 3-style controls for PHI paths**; API Security Top 10, Web Top 10 and LLM Top 10 as review checklists (`references/owasp-*.md`). HIPAA Security Rule safeguards (administrative, physical, technical) are used as a design lens — **source not yet verified**, see `references/README.md`; this repo does not itself establish compliance.

Review checklist (QA blocks release on any unchecked, applicable item):

- **Broken object-level authorization** — every `/{id}` route verifies the resource belongs to the caller (tenant filter), tested with a second user.
- **Broken authentication** — tokens are opaque, expiring, revocable (logout deletes). Never accept tokens in query strings: file and PDF links use short-lived signed URLs (`app/core/signed_urls.py`, ADR-015); the legacy `?token=` is off in production and removed once `medios-app` migrates. Rate-limit auth routes.
- **Broken object-property-level authorization / mass assignment** — response models whitelist fields; request models forbid extra fields; never `**body` into a DB update.
- **Unrestricted resource consumption** — body-size limits, upload limits (type by magic bytes), pagination caps (`limit` ≤ 100), per-user rate/usage limits that are enforced and shared across processes (the in-memory burst limiter is not sufficient behind >1 worker).
- **Broken function-level authorization** — admin routes use `is_admin`; test the negative case.
- **SSRF / unsafe consumption of APIs** — outbound URLs never come from user input; timeouts on every outbound call; validate LLM/OCR output as untrusted data.
- **Security misconfiguration** — explicit CORS allowlist (no wildcard with credentials), security headers, debug off, `/docs` restricted in production, no default credentials.
- **Injection** — no string-built queries; reject dict/operator values (`$ne`, `$where`) in user-supplied filters; validate types before querying Mongo.
- **Improper inventory management** — all routes live under `/api`, versioned when breaking; routes documented through the OpenAPI schema.
- **LLM-specific** — prompt-injection assumptions (documents are untrusted), no PHI in prompts to external models without the `phi_guard` path, AI output is a draft, never auto-committed as knowledge.
- **Logging & monitoring** — security events (auth failures, admin actions, PHI access) go to `audit_logs`/`audit_events` without clinical content.
- **Supply chain** — locked deps, `pip-audit`, no unvetted packages, AI provider access only through `app/services/ai.py` (`anthropic` SDK, key from `ANTHROPIC_API_KEY`).

## 6. Accessibility standard

The UI is in `medios-app`; this API's duty is to make an accessible UI possible (WCAG 2.2, `references/wcag-2-2.md`):

- Error responses carry plain-language `detail` strings (no codes-only), stable field names for form-level association, and one error per field in validation output.
- Every image/ECG/attachment record includes a text alternative or `description` field and a content type; PDFs generated by `build_pdf` have a title, language and logical reading order, and don't rely on colour alone to convey severity.
- Dates/units are ISO 8601 / explicit units so assistive tech and localisation work; no information encoded only by position or colour in API-delivered content.
- Timeouts/expiry are announced via `401` + `detail: "Session expired"` so the client can warn the user (WCAG 2.2.1).
- Any contract change that affects labels, errors or content structure is reviewed by the Design role against WCAG 2.2 AA before merge.

## 7. Production-ready definition (Definition of Done)

A change ships only when all are true:

1. ✅ Design gate: contract + accessibility + clinical-safety notes written (for features).
2. ✅ Architect gate: SOLID/security design review recorded; ADR if a decision was made.
3. ✅ `./tasks.ps1 check` green: ruff, mypy (no new errors), bandit, pip-audit, tests.
4. ✅ Tests: new unit + integration tests; coverage on changed lines ≥ 80 %.
5. ✅ OWASP checklist in section 5 reviewed by QA.
6. ✅ Config documented in `.env.example`; no secrets in diff.
7. ✅ Observability: health endpoint reflects dependencies, logs contain request IDs, errors are monitored.
8. ✅ Operability: container builds, runs as non-root, has healthcheck, migrations are idempotent, rollback steps are in the PR.
9. ✅ Docs: `MEMORY.md`/`DECISIONS.md`/`WORKFLOWS.md` updated if behaviour or process changed.

## 8. Specialised agent roles (Design → Architect → Develop → QA → Deploy)

Role definitions for Claude Code live in `.claude/agents/` (`design`, `architect`, `develop`, `qa`, `deploy`). One role = one hat; a single human may wear several but must record handoffs in the PR.

| # | Role | Owns | Input | Output (handoff artifact) | Exit gate |
|---|---|---|---|---|---|
| 1 | **Design** | User flows, API contract, accessibility, clinical-safety requirements | Request / issue | `docs/specs/<feature>.md`: goals, endpoints, payloads, error cases, a11y + safety notes, acceptance criteria | Acceptance criteria are testable; a11y and PHI impact stated |
| 2 | **Architect** | Module boundaries, data model, threat model, ADRs, SOLID review | Spec | Design note + ADR entry in `DECISIONS.md`; module/interface sketch; threat model against section 5 | Boundaries & security approach agreed; no unresolved risks |
| 3 | **Develop** | Implementation, unit/integration tests, lint/type cleanliness | Spec + design note | PR with code, tests, `.env.example` and docs updates | `check` green locally; self-review done |
| 4 | **QA** | Verification, regression, security/a11y review, release recommendation | PR + spec | QA report in PR: tests run, OWASP checklist, a11y check, defects | Verdict **PASS** or **BLOCK** with defect list. QA has veto. |
| 5 | **Deploy** | CI/CD, environments, secrets, rollout, rollback, release notes | QA-passed PR | Release notes, deployed version, verified health, rollback plan | Post-deploy smoke test passes; rollback confirmed possible |

### Collaboration rules

1. **Strict order.** Work moves forward only after the previous role's exit gate; it moves backward whenever a later role finds a gap (QA → Develop for defects, QA/Develop → Architect for design flaws, anyone → Design for unclear requirements).
2. **Written handoffs only.** Each handoff is a file or PR comment containing the artifact above; verbal/implicit context doesn't count.
3. **No self-approval.** The role that produced an artifact can't sign off the same artifact. QA never fixes code it is reviewing; Develop never marks its own PR PASS.
4. **Scoped authority.** Design doesn't write code; Architect doesn't merge features; Develop doesn't change CI or deploy config; QA doesn't change production code; Deploy doesn't change application behaviour (only config/pipeline).
5. **Veto & escalation.** QA (quality/security) and Architect (design integrity) can block. Disagreements go to the human owner with both positions written down; the decision is recorded in `DECISIONS.md`.
6. **Parallelism.** Roles may run concurrently on *different* features; two Develop agents never edit the same files at once.
7. **Evidence over claims.** Say "tests pass" only with the command and result; say "verified" only for things actually run. Failures and skipped steps are reported, not hidden.
8. **Context hygiene.** Each role reads `MEMORY.md` first and updates it when it learns something non-obvious; ADRs go in `DECISIONS.md`.
9. **Hotfix path.** Production incidents may collapse Design/Architect into a short note, but QA and Deploy gates stay mandatory; a retro entry is added to `DECISIONS.md` afterward.

---
<!-- Everything below is generated and maintained by `code-review-graph install`; keep it as one block. -->

<!-- code-review-graph MCP tools -->
## MCP Tools: code-review-graph

**This project has a knowledge graph. Start with the code-review-graph
MCP tools to narrow scope, then read the source.** The graph is cheaper than scanning files and
gives you structural context (callers, dependents, test coverage) that file search cannot.

### When to use graph tools FIRST

- **Exploring code**: `semantic_search_nodes_tool(include_source=True, expand_neighbors=True)`
- **Understanding impact**: `get_impact_radius_tool` instead of manually tracing imports
- **Code review**: `detect_changes_tool` + `get_review_context_tool` instead of reading entire files
- **Finding relationships**: `query_graph_tool` with callers_of/callees_of/imports_of/tests_for
- **Architecture questions**: `get_architecture_overview_tool` + `list_communities_tool`

### Verify in the source

- Answer from `include_source=True, expand_neighbors=True`; read a file only if truncated.
- Do not change code from graph output alone: for any non-trivial change,
  read the implementation and the relevant tests before concluding.
- Verify the exact source when touching behavior, database logic, migrations, retries, fallbacks,
  recovery, or compatibility code.
- When the graph and the source disagree, the source wins. The graph may be stale.
- An empty graph result can mean "not indexed" or "not statically visible", not "does not exist".

### Key Tools

| Tool | Use when |
| ------ | ---------- |
| `detect_changes_tool` | Reviewing code changes — gives risk-scored analysis |
| `get_review_context_tool` | Need source snippets for review — token-efficient |
| `get_impact_radius_tool` | Understanding blast radius of a change |
| `get_affected_flows_tool` | Finding which execution paths are impacted |
| `query_graph_tool` | Tracing callers, callees, imports, tests, dependencies |
| `semantic_search_nodes_tool` | Finding functions/classes by name or keyword |
| `get_architecture_overview_tool` | Understanding high-level codebase structure |
| `refactor_tool` | Planning renames, finding dead code |

### Workflow

1. The graph auto-updates on file changes (via hooks).
2. Use `detect_changes_tool` for code review.
3. Use `get_affected_flows_tool` to understand impact.
4. Use `query_graph_tool` pattern="tests_for" to check coverage.
<!-- /code-review-graph MCP tools -->
