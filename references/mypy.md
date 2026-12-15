# mypy: Configuration and Gradual Adoption

- Source: https://mypy.readthedocs.io/en/stable/config_file.html ; https://mypy.readthedocs.io/en/stable/existing_code.html
- Retrieved: 2026-12-16
- Version: stable docs describe mypy 2.4.1 (as stated by the page).

## Key points

- Global options go under `[tool.mypy]` in `pyproject.toml` (TOML syntax, lowercase booleans). Global-only options include `files`, `mypy_path`, `plugins`, and cache settings. `exclude` may be a regex string or array of regexes.
- Per-module settings use `[[tool.mypy.overrides]]` with `module = "pkg.*"` (single name or list). Precedence runs: inline comments, exact module names, wildcard patterns, command-line flags, then top-level file options; structured wildcards (`foo.bar.*`) rank by specificity.
- `strict = true` turns on all optional strictness checks; its exact set can change between releases. Individual flags: `disallow_untyped_defs`, `disallow_any_generics`, `warn_unreachable`, `strict_equality`, `warn_return_any`, `warn_unused_configs`. Avoid `strict_optional = false`.
- The config page does not mention the Pydantic plugin; use Pydantic's own docs for the plugin path.
- Gradual adoption: start with a subset, use `# type: ignore` for errors you are not ready to fix, share one config, pin the mypy version, run in CI, silence not-yet-ready modules with per-module `ignore_errors`, use `ignore_missing_imports` for untyped third-party packages, annotate high-impact modules first, tighten per module over time, and use the mypy daemon for large code bases.
- There is no dedicated "baseline" file feature on that page; the equivalents are per-module suppression, per-module strictness and line-level ignores.

## Applies to medios-api

- Start with `[tool.mypy] python_version = "3.12"`, `warn_unused_configs = true`, `warn_return_any = true`, then enable `disallow_untyped_defs` via overrides for new/clean packages (e.g. auth, models) first.
- List legacy modules in a `[[tool.mypy.overrides]]` with `ignore_errors = true` as the "baseline", and delete entries as modules get fixed so the list only shrinks.
- Use `ignore_missing_imports` overrides narrowly for specific untyped libs (e.g. motor, if stubs are lacking) rather than globally.
- Pin the mypy version in the dev dependency group and run `uv run mypy` in CI to prevent regressions.
- Type-check Pydantic models/FastAPI signatures: `Annotated` dependency aliases keep full type information (per the FastAPI docs).
- Verify the Pydantic mypy plugin configuration against Pydantic docs before enabling `plugins`.
