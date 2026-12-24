"""Uploaded files (ECG photos, prescriptions, guideline documents), kept in the app's own MongoDB.

Files uploaded before this lived in Emergent's storage. They are still readable through `legacy_get` when the server
has an Emergent key; new files never go there. It raises FileMissing when the old storage says there is no such file. Calls block, so run them in a worker thread.
"""
from __future__ import annotations
import logging
from typing import Callable, Dict, Optional, Tuple

import gridfs

logger = logging.getLogger("medios.files")


class FileUnavailable(Exception):
    """The old storage could not be asked right now; the file may well still exist."""


class FileMissing(Exception):
    """The file is in neither the database nor (if configured) the old storage."""


class FileStore:
    def __init__(self, db, legacy_get: Optional[Callable[[str], Tuple[bytes, str]]] = None):
        self._bucket = gridfs.GridFSBucket(db, bucket_name="files")
        self._legacy_get = legacy_get

    def put(self, path: str, data: bytes, content_type: str) -> Dict[str, object]:
        older = [f._id for f in self._bucket.find({"filename": path})]
        self._bucket.upload_from_stream(path, data, metadata={"content_type": content_type})
        for file_id in older:  # only after the new copy is safely stored
            self._bucket.delete(file_id)
        return {"path": path, "size": len(data)}

    def get(self, path: str) -> Tuple[bytes, str]:
        try:
            with self._bucket.open_download_stream_by_name(path) as f:
                return f.read(), (f.metadata or {}).get("content_type") or "application/octet-stream"
        except gridfs.NoFile:
            pass
        if self._legacy_get:
            try:
                return self._legacy_get(path)
            except FileMissing:
                raise
            except Exception as ex:
                logger.warning("old storage could not return a file: %s", type(ex).__name__)
                raise FileUnavailable(path) from ex
        raise FileMissing(path)
