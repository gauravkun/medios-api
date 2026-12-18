"""Object storage in GridFS (the application's own MongoDB), ADR-022.

The functions are synchronous on purpose: every caller already runs them in a thread pool, and GridFS needs
the synchronous driver. The `path` strings are the same ones stored in `attachments.storage_path`.
"""

from typing import Optional

from gridfs import GridFS
from gridfs.errors import NoFile
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from app.core.config import DB_NAME, MONGO_URL

_fs: Optional[GridFS] = None


class StorageError(Exception):
    """Storage failed or the object does not exist. The message is safe to log (no file content)."""


def _bucket() -> GridFS:
    global _fs
    if _fs is None:
        _fs = GridFS(MongoClient(MONGO_URL)[DB_NAME])
    return _fs


def put_object(path: str, data: bytes, content_type: str) -> dict:
    try:
        _bucket().put(data, filename=path, content_type=content_type)
    except PyMongoError as ex:
        raise StorageError("could not store object") from ex
    return {"path": path, "size": len(data)}


def get_object(path: str) -> tuple[bytes, str]:
    try:
        f = _bucket().get_last_version(path)
        return f.read(), getattr(f, "content_type", None) or "application/octet-stream"
    except NoFile as ex:
        raise StorageError("object not found") from ex
    except PyMongoError as ex:
        raise StorageError("could not read object") from ex
