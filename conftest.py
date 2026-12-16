"""Pytest hooks: classify tests by folder without editing every legacy file (ADR-005).

`tests/unit/**` run with no services and get the `unit` marker; everything else (`tests/integration/**`) needs
Mongo and a running API and gets the `integration` marker. An explicit marker on a test always wins.
"""

import os

import pytest

# Legacy integration tests read this at import time; a default lets collection succeed without a server.
os.environ.setdefault("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001")


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.get_closest_marker("unit") or item.get_closest_marker("integration"):
            continue
        in_unit = "unit" in item.path.parts[-3:-1]  # .../tests/unit/<file>.py
        item.add_marker(pytest.mark.unit if in_unit else pytest.mark.integration)
