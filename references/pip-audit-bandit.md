# pip-audit and Bandit

- Source: https://github.com/pypa/pip-audit (project README) ; https://bandit.readthedocs.io/en/latest/ ; https://bandit.readthedocs.io/en/latest/start.html ; https://bandit.readthedocs.io/en/latest/man/bandit.html ; https://bandit.readthedocs.io/en/latest/config.html
- Retrieved: 2026-12-16
- Version: pip-audit README states no current release (pre-commit example pins v2.10.1; requires Python 3.10+). Bandit docs ("latest") state no version. Note: pip-audit's source is its official GitHub README, not a separate docs site.

## Key points

pip-audit
- With no input it audits the current environment (`-l` skips non-local packages). `-r FILE` audits requirements files; `pip-audit .` audits a local project (`pyproject.toml` or `pylock.*.toml`); `--locked` audits lock files from a project path.
- `--no-deps` needs exact pins; `--require-hashes` needs pins plus hashes; `--disable-pip` only works with those.
- Services: `-s osv|pypi|esms` (default `pypi`). Output: `--format columns|json|cyclonedx-json|cyclonedx-xml|markdown`; `--desc`, `--aliases`; `--ignore-vuln ID`; `--fix` (with `--dry-run`); `--strict` fails if any dependency cannot be collected.
- Exit codes: 0 no known vulnerabilities, 1 vulnerabilities found. It deliberately does not suppress exit codes (use `|| true` if you must).
- CI: official GitHub Action `pypa/gh-action-pip-audit` and a pre-commit hook. It is not a static analyzer and does not protect against malicious packages; auditing `-r` input is roughly like installing it.

Bandit
- Finds common security issues by building an AST per file and running plugins; install via pip (extras: `bandit[toml]`, `bandit[baseline]`, `bandit[sarif]`).
- Run `bandit -r <path>`. Filters: `-l/-ll/-lll` or `--severity-level`, `-i/-ii/-iii` or `--confidence-level`; select tests with `-t`, skip with `-s`; exclude paths with `-x`; formats include json, sarif, txt, xml; `-o` writes a file.
- Config: `[tool.bandit]` in `pyproject.toml`, but it is not auto-discovered, so pass `-c pyproject.toml` (needs the toml extra). Keys `tests`, `skips`, `exclude_dirs`.
- `# nosec` suppresses a line, optionally limited to IDs (`# nosec B602`); `--ignore-nosec` disables suppression. Add an explanatory comment.
- Baseline: `-b baseline.json` ignores findings already in a JSON report created with `-f json -o`.
- `--exit-zero` exits 0 even with findings. The fetched pages do not document the default exit codes, so confirm against `bandit --help` or behavior before relying on them in CI.

## Applies to medios-api

- Add a CI job: `uv export` (or `uv run pip-audit --locked .` if supported by the installed version; verify) so dependencies are audited from the lock, failing the build on exit 1; triage with `--ignore-vuln` only with a documented reason and expiry.
- Run pip-audit on a schedule as well as per PR, since new advisories appear without code changes.
- Run `uv run bandit -c pyproject.toml -r app -ll` (adjust package path); skip tests dir or accept B101 there. Use a JSON baseline only for pre-existing accepted findings, so new issues still fail.
- Keep Ruff's `S` rules on for fast feedback and Bandit for a second opinion; treat `# nosec`/`# noqa: S...` as reviewable exceptions, each with a reason.
- Do not rely on exit-code assumptions for Bandit until verified in the pinned version.
