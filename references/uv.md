# uv: Projects, Lockfile, Dependency Groups, Sync and Run

- Source: https://docs.astral.sh/uv/concepts/projects/sync/ ; .../projects/layout/ ; .../projects/dependencies/ ; .../projects/run/ (all under https://docs.astral.sh/uv/concepts/)
- Retrieved: 2026-12-16
- Version: pages state no uv release number (page footers show dates of 14 Oct 2026 and 3 Dec 2026).

## Key points

- A project is marked by `pyproject.toml`; uv keeps `.venv` and `uv.lock` beside it. Commit `pyproject.toml` and `uv.lock`; do not commit `.venv`. The layout page does not mention `.python-version`.
- `uv.lock` is a cross-platform lockfile, created/updated by `uv lock`, `uv sync` and `uv run`. Do not hand-edit it.
- `uv run` locks and syncs automatically before running the command, in `.venv`.
- `--locked`: do not update the lockfile; error if it is out of date (`uv lock --check` is equivalent). `--frozen`: use the lockfile as is without checking freshness. `--no-sync`: skip the environment check.
- A lockfile becomes outdated when dependencies are added/changed incompatibly in `pyproject.toml`; a newer upstream release does not make it outdated (upgrade explicitly with `uv lock --upgrade`).
- `uv sync` is exact (removes packages not selected); `uv run` is inexact by default (`--exact` / `--inexact` switch).
- Dependency groups use the PEP 735 `[dependency-groups]` table; they are local and not published metadata. `uv add --dev` writes to the `dev` group, which is installed by default for `run`/`sync`. `tool.uv.default-groups` changes defaults; `--no-dev`, `--only-dev`, `--no-group X`, `--no-default-groups` adjust per command. Groups can include others via `{include-group = "..."}`.
- `uv run --with pkg==ver` adds a dependency for one invocation only. The run page does not cover `--group`/`--no-dev` details.

## Applies to medios-api

- CI should install with `uv sync --locked` so a stale `uv.lock` fails the build instead of silently re-resolving (`uv lock --check` can be a separate gate).
- Run tools through `uv run pytest -n auto`, `uv run ruff check`, `uv run mypy` so they use the locked environment.
- Put pytest, pytest-xdist, pytest-asyncio, ruff, mypy, bandit, pip-audit in `[dependency-groups]` (e.g. `dev`, optionally a separate `security` or `lint` group); production images should install without dev groups (`--no-dev`).
- Commit `uv.lock`; review lockfile diffs as dependency changes in PRs, and upgrade deliberately with `uv lock --upgrade-package <name>`.
- Python >=3.14 (pinned 3.14.11 in `.python-version`) is declared via `requires-python`; keep the lock resolved for it.
