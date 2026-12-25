# Ruff: Configuration and Rule Sets (flake8-bandit S, bugbear B)

- Source: https://docs.astral.sh/ruff/configuration/ ; https://docs.astral.sh/ruff/linter/ ; https://docs.astral.sh/ruff/rules/ (rules page: only the first ~100k of ~215k characters were read; S and B sections were covered)
- Retrieved: 2026-12-16
- Version: pages state no Ruff version; rules page references stabilisations up to the 0.17.x line.

## Key points

- Config lives in `pyproject.toml` under `[tool.ruff]`; linter options under `[tool.ruff.lint]`, formatter under `[tool.ruff.format]`.
- Defaults: `line-length = 88`; `target-version` defaults to py311 but is inferred from `requires-python` when available; formatter uses double quotes, spaces.
- Selection: `lint.select` sets the base set, `lint.extend-select` adds to defaults, `lint.ignore` removes. CLI options override config. `per-file-ignores` maps globs to rule codes (docs example ignores E402 in `__init__.py` and tests).
- `ruff check --fix` applies safe fixes only; unsafe fixes need `--unsafe-fixes`. `# noqa: CODE` suppresses a line; `RUF100` flags unused suppressions; `--add-noqa` helps adopting on existing code.
- Exit codes: 0 no violations (or all fixed), 1 violations found, 2 abnormal termination (bad config/internal error). `--exit-zero` and `--exit-non-zero-on-fix` modify this.
- flake8-bandit (`S`): few rules are on by default (only S102, S110, S112 per the table), so select `S` explicitly. Examples: S101 assert use, S307 eval, S501 requests without cert verification, S506 unsafe YAML load, S608 possible SQL injection from string building.
- flake8-bugbear (`B`): part of the default set for many rules; pedantic ones (B904 raise-without-from, B905 zip without strict) need explicit selection. B006 mutable defaults, B008 calls in defaults.

## Applies to medios-api

- Suggested starting point in `pyproject.toml`: `[tool.ruff.lint] extend-select = ["E","F","I","B","S","UP","ASYNC"]` (verify each prefix on the rules page), with `requires-python = ">=3.14"` driving the target version.
- Add `[tool.ruff.lint.per-file-ignores] "tests/**" = ["S101"]` so pytest asserts are allowed while S101 stays on in app code.
- B008 will flag FastAPI's `Depends(...)` in argument defaults; prefer `Annotated[T, Depends(...)]` (works on the pinned FastAPI) or configure `lint.flake8-bugbear.extend-immutable-calls` (option name to be verified in the Ruff settings reference; not fetched).
- Enable B904 so `raise HTTPException(...) from exc` is used inside except blocks, avoiding swallowed causes.
- In CI run `uv run ruff check .` and `uv run ruff format --check .`; non-zero exit fails the job. Adopt on existing code with `--add-noqa` if the first run is noisy.
- S rules complement but do not replace bandit and pip-audit.
