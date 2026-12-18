# Pydantic v2: Validation, Strict Mode, Settings Essentials

- Source: https://pydantic.dev/docs/validation/latest/concepts/strict_mode/ ; .../concepts/validators/ ; .../concepts/models/ ; .../concepts/pydantic_settings/ (all under https://pydantic.dev/docs/validation/latest/; the old docs.pydantic.dev/latest URLs 301-redirect here)
- Retrieved: 2026-12-16
- Version: pages track "latest" and name no single release; the models page mentions features up to v2.14. Settings page documents the separate `pydantic-settings` package. Repo requires Pydantic >=2.5, so newer features may not be available.

## Key points

Strict mode
- Default (lax) mode coerces, e.g. `'123'` to `123`; strict mode raises instead.
- Enable per call (`model_validate(..., strict=True)`), per field (`Field(strict=True)` or `StrictInt`/`StrictStr`/`StrictBool`...), or per model (`ConfigDict(strict=True)`); a field can opt out with `Field(strict=False)`.
- JSON input is still looser for some types (dates/times accept strings).
- Turning strict on in an existing app can break clients that relied on coercion; monitor failures when rolling out.

Models
- `model_validate()` (dict/instance), `model_validate_json()`, `model_validate_strings()`.
- `model_config = ConfigDict(extra='forbid')` rejects unknown keys (default is `ignore`; `allow` keeps extras).
- `frozen=True` makes instances immutable (shallow only).
- `model_dump()` / `model_dump_json()` serialize.

Validators
- Field validator modes: after (typed value), before (raw input), plain (replaces validation), wrap (gets a handler). Available as `Annotated[...]` metadata or `@field_validator` on a classmethod.
- Model validators: after (instance method, return self), before (raw data), wrap.
- Raise `ValueError` (or `PydanticCustomError`); `assert` is skipped under `python -O`.
- `ValidationInfo` exposes `data` (earlier fields), `context`, `mode`, `field_name`.

Settings (`pydantic-settings`)
- Subclass `BaseSettings`; fields are read from env vars (case-insensitive), with optional `env_prefix`, `.env` via `env_file`, and `secrets_dir`.
- Per the page, environment variables take priority over dotenv values; init kwargs override config.
- Values are validated (defaults too, unlike `BaseModel`); complex types are parsed as JSON; `extra='forbid'` by default errors on unknown dotenv entries.
- The page does not explain `SecretStr` itself.

## Applies to medios-api

- Give every request model `ConfigDict(extra='forbid')` so unexpected fields (including mass-assignment attempts like `role`/`is_admin`) fail with 422.
- Use strict types (`StrictStr`, `StrictInt`, `StrictBool`) on security-relevant and clinical numeric fields (doses, ages) to avoid silent coercion; roll out with tests since it changes accepted input.
- Constrain with `Field(min_length=, max_length=, ge=, le=, pattern=)` to bound sizes of strings/lists; this also limits NoSQL-injection surface (typed fields cannot be dicts).
- Load config through a `BaseSettings` class (env vars, no secrets in code); use `SecretStr` for DB URI/JWT secret (SecretStr semantics not verified on the fetched page; confirm in the Pydantic types docs).
- Separate input, DB and response models; prefer `frozen=True` for value objects and use `model_dump()` to build Mongo documents explicitly.
- Prefer `@field_validator` after-mode for normalisation and avoid `assert` in validators.
