"""Pytest hooks: classify tests by marker without editing every legacy file (ADR-005).

Pure-logic modules are `unit`; everything else is `integration` (needs Mongo + a running API).
"""

import os

import pytest

# Legacy integration tests read this at import time; a default lets collection succeed without a server.
os.environ.setdefault("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001")

UNIT_FILES: set[str] = set()  # unit tests live in tests/unit and carry the marker explicitly


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.get_closest_marker("unit") or item.get_closest_marker("integration"):
            continue
        name = item.path.name
        item.add_marker(pytest.mark.unit if name in UNIT_FILES else pytest.mark.integration)
