# references/ — verified documentation index

Every note here was written only from official pages fetched on **2026-12-16** (source URL, version and retrieval date are in each file's header). Notes paraphrase; they do not replace the source. Re-verify yearly or on a major version change (DECISIONS.md ADR-008).

| Note | Topic |
|---|---|
| owasp-api-top10.md · owasp-asvs.md · owasp-top10-web.md · owasp-llm-top10.md | Security baselines used in CLAUDE.md §5 |
| wcag-2-2.md | Accessibility baseline (CLAUDE.md §6); only part of the long spec was read |
| fastapi-security-and-deps.md · motor-pymongo.md · pydantic-v2.md | Framework/data layer |
| uv.md · ruff.md · mypy.md · pytest-and-xdist.md · pip-audit-bandit.md | Tooling configured in pyproject.toml / CI |
| twelve-factor.md | Config, logs, disposability |

## Known gaps (not written from memory on purpose)
- **HIPAA Security Rule** (hhs.gov returned HTTP 403 to automated fetches) — fetch manually or via a browser, then add `hipaa-security-rule.md`.
- **SOLID principles** (original source unreachable) — CLAUDE.md §4 states the principles in repo terms; the source is unverified.
- Unfetched detail noted inside notes: FastAPI `yield` dependencies, async tests, bearer/JWT tutorials; MongoDB operator-injection guidance; bandit exit codes; OWASP LLM Top 10 *2026* list (page links it; 2025 edition is what was read).
- Motor docs state the library is deprecated; the repo migrated to the PyMongo Async API (ADR-019). `motor-pymongo.md` is kept for the deprecation facts and the injection notes.
