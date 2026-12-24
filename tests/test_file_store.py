"""file_store against a real MongoDB (skipped if none is running). Uses its own throwaway database.
Run: uv run pytest tests/test_file_store.py -n 0
"""
import os
import sys
import uuid

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from file_store import FileMissing, FileStore, FileUnavailable  # noqa: E402


@pytest.fixture
def db():
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=1500)
    try:
        client.admin.command("ping")
    except PyMongoError:
        pytest.skip("no MongoDB running")
    name = f"test_files_{uuid.uuid4().hex[:8]}"
    yield client[name]
    client.drop_database(name)


def test_round_trip_larger_than_one_document(db):
    data = os.urandom(17 * 1024 * 1024)  # MongoDB documents stop at 16 MB; files must not
    store = FileStore(db)
    assert store.put("medios/a.png", data, "image/png") == {"path": "medios/a.png", "size": len(data)}
    assert store.get("medios/a.png") == (data, "image/png")


def test_replacing_a_file_keeps_one_copy(db):
    store = FileStore(db)
    store.put("p", b"one", "text/plain")
    store.put("p", b"two", "image/png")
    assert store.get("p") == (b"two", "image/png")
    assert db["files.files"].count_documents({}) == 1 and db["files.chunks"].count_documents({}) == 1


def test_missing_file(db):
    with pytest.raises(FileMissing):
        FileStore(db).get("nope")


def test_old_files_are_read_from_the_previous_storage(db):
    store = FileStore(db, legacy_get=lambda path: (b"old " + path.encode(), "image/jpeg"))
    assert store.get("x") == (b"old x", "image/jpeg")
    store.put("x", b"new", "image/png")
    assert store.get("x") == (b"new", "image/png")


def test_old_storage_says_the_file_does_not_exist(db):
    def absent(path):
        raise FileMissing(path)
    with pytest.raises(FileMissing):
        FileStore(db, legacy_get=absent).get("x")


def test_old_storage_failing_does_not_mean_the_file_is_gone(db):
    def down(path):
        raise RuntimeError("timed out")
    with pytest.raises(FileUnavailable):
        FileStore(db, legacy_get=down).get("x")
