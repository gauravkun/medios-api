"""The migration runner (ADR-023): ordering, records, skipping, failure handling. Uses a tiny fake database."""

import asyncio
import os
import re

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.core import migrate  # noqa: E402

pytestmark = pytest.mark.unit


class FakeCursor:
    def __init__(self, docs):
        self.docs = docs

    def __aiter__(self):
        async def gen():
            for d in self.docs:
                yield d

        return gen()


class FakeCollection:
    def __init__(self):
        self.docs = {}

    def find(self, query=None, projection=None):
        q = query or {}
        return FakeCursor([dict(d) for d in self.docs.values() if all(d.get(k) == v for k, v in q.items())])

    async def update_one(self, flt, update, upsert=False):
        doc = self.docs.setdefault(flt["_id"], {"_id": flt["_id"]})
        doc.update(update["$set"])


class FakeDB:
    def __init__(self):
        self.cols = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCollection())


@pytest.fixture
def steps(monkeypatch):
    """Replace the real migrations with three recording fakes."""
    calls = []

    def make(name, fail=False):
        async def run(db):
            calls.append(name)
            if fail:
                raise RuntimeError("boom")

        return migrate.Migration(name, f"fake {name}", run)

    monkeypatch.setattr(migrate, "MIGRATIONS", (make("0001_a"), make("0002_b"), make("0003_c")))
    return calls, make


def test_registry_ids_are_ordered_unique_and_numbered():
    ids = [m.id for m in migrate.MIGRATIONS]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"\d{4}_[a-z0-9_]+", i) for i in ids)


def test_pending_run_in_order_and_are_recorded(steps):
    calls, _ = steps
    db = FakeDB()
    assert asyncio.run(migrate.run_pending(db)) == ["0001_a", "0002_b", "0003_c"]
    assert calls == ["0001_a", "0002_b", "0003_c"]
    rec = db[migrate.STATE].docs["migration:0002_b"]
    assert rec["kind"] == "migration" and rec["migration_id"] == "0002_b" and "applied_at" in rec


def test_second_run_skips_everything(steps):
    calls, _ = steps
    db = FakeDB()
    asyncio.run(migrate.run_pending(db))
    calls.clear()
    assert asyncio.run(migrate.run_pending(db)) == []
    assert calls == []


def test_only_new_migrations_run_later(steps, monkeypatch):
    calls, make = steps
    db = FakeDB()
    asyncio.run(migrate.run_pending(db))
    calls.clear()
    monkeypatch.setattr(migrate, "MIGRATIONS", (*migrate.MIGRATIONS, make("0004_d")))
    assert asyncio.run(migrate.run_pending(db)) == ["0004_d"] and calls == ["0004_d"]


def test_failure_stops_the_chain_and_is_not_recorded(steps, monkeypatch):
    calls, make = steps
    monkeypatch.setattr(migrate, "MIGRATIONS", (make("0001_a"), make("0002_b", fail=True), make("0003_c")))
    db = FakeDB()
    with pytest.raises(migrate.MigrationError, match="0002_b failed"):
        asyncio.run(migrate.run_pending(db))
    assert calls == ["0001_a", "0002_b"]
    assert set(db[migrate.STATE].docs) == {"migration:0001_a"}
    # After the cause is fixed the failed one is retried and the rest follow.
    monkeypatch.setattr(migrate, "MIGRATIONS", (make("0001_a"), make("0002_b"), make("0003_c")))
    calls.clear()
    assert asyncio.run(migrate.run_pending(db)) == ["0002_b", "0003_c"]


def test_startup_hook_runs_when_auto_and_only_warns_when_not(steps, caplog):
    calls, _ = steps
    db = FakeDB()
    with caplog.at_level("WARNING", logger="medios"):
        assert asyncio.run(migrate.ensure_migrated(db, auto=False)) == []
    assert calls == [] and "migrations pending" in caplog.text
    assert asyncio.run(migrate.ensure_migrated(db, auto=True)) == ["0001_a", "0002_b", "0003_c"]
    assert asyncio.run(migrate.ensure_migrated(db, auto=True)) == []


def test_incomplete_clinical_foundation_is_a_failure(monkeypatch):
    from app.clinical import migrations

    async def incomplete(db, seed=True):
        return {"status": "incomplete", "missing": ["x"], "errors": ["e"]}

    monkeypatch.setattr(migrations, "apply", incomplete)
    with pytest.raises(migrate.MigrationError, match="incomplete"):
        asyncio.run(migrate._clinical_foundation(FakeDB()))
