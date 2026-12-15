# pytest, pytest-asyncio and pytest-xdist

- Source: https://docs.pytest.org/en/stable/reference/customize.html ; https://docs.pytest.org/en/stable/how-to/mark.html ; https://pytest-asyncio.readthedocs.io/en/stable/concepts.html ; https://pytest-xdist.readthedocs.io/en/stable/distribution.html
- Retrieved: 2026-12-16
- Version: none of the pages state a release number (all "stable" docs). The config page notes `[tool.pytest]` needs pytest 9.0+, while `[tool.pytest.ini_options]` works since pytest 6.0.

## Key points

pytest config
- In `pyproject.toml` use `[tool.pytest.ini_options]` (string-style values, pytest 6+) or native-TOML `[tool.pytest]` (pytest 9+). Example keys: `minversion`, `addopts`, `testpaths`.
- Only the first matching config file is used (order: pytest.toml, .pytest.toml, pytest.ini, .pytest.ini, pyproject.toml, tox.ini, setup.cfg); no merging. The config file's directory becomes `rootdir`, which does not affect `sys.path`.
- Markers: register under `markers` in config; unregistered ones only warn, so add `--strict-markers` to `addopts` to make typos errors. Built-ins: `skip`, `skipif`, `xfail`, `parametrize`, `usefixtures`, `filterwarnings`. Select with `-m "not slow"`.

pytest-asyncio
- Modes: strict (default; needs `asyncio` marker and `@pytest_asyncio.fixture`) and auto (all async tests/fixtures handled automatically; recommended for asyncio-only projects).
- One event loop per collector scope; default is per-function for maximum isolation; `loop_scope` on the mark lets tests share a wider loop. Async tests run sequentially.

pytest-xdist
- `-n auto` (physical cores), `-n logical`, `-n N`, `-n 0` (disable). `--maxprocesses` caps the count.
- `--dist` modes: `load` (default; may split related tests and repeat expensive fixtures), `loadscope` (module/class grouped; class grouping beats module), `loadfile` (one file per worker), `loadgroup` (by `xdist_group` mark), `worksteal` (idle workers steal work; better for uneven durations), `no`.

## Applies to medios-api

- Configure `[tool.pytest.ini_options]` with `testpaths = ["tests"]`, `addopts = "--strict-markers"` and registered markers (e.g. `integration`, `slow`) so `-m "not integration"` works for fast runs.
- Prefer `asyncio_mode = "auto"` (single-framework asyncio project) when testing Motor-backed code; keep fixture loop scope consistent to avoid "attached to a different loop" problems with a shared Motor client (that failure mode is general knowledge, not stated on the pages).
- Under xdist, each worker is a separate process: give each worker its own Mongo database/collection names (e.g. suffix with the worker id) so parallel tests never share patient-like data or collide.
- Use `--dist loadscope` when module-scoped fixtures (app, DB setup) are expensive, so they are not rebuilt on every worker; try `worksteal` if durations are uneven.
- Run in CI as `uv run pytest -n auto`; use `-n 0` to debug a failing test serially.
