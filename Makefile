.PHONY: setup lint format types security test-unit test-int check
setup: ; uv sync --locked && uv run pre-commit install --hook-type pre-push
lint: ; uv run ruff check . && uv run ruff format --check $$(git diff --name-only --diff-filter=A HEAD -- '*.py')
format: ; uv run ruff format .
types: ; uv run mypy
security: ; uv run bandit -c pyproject.toml -r app server.py -q -ll && uv run pip-audit --strict --skip-editable --ignore-vuln CVE-2026-137940
test-unit: ; uv run pytest tests/unit -m unit -n 0
test-int: ; uv run pytest tests/integration -m integration -n 0
check: lint types security test-unit
