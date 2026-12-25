"""ClinicalRepo — the ONLY sanctioned data-access path for clinical collections.

`owner_id` on a document does not protect anything by itself; this layer enforces it:
- Tenant collections: owner_id is always taken from the authenticated user (client
  value ignored); every read/update/delete is filtered by owner_id; writes that
  reference an encounter/assessment/patient must reference one the user owns.
- Knowledge collections: readable by any authenticated user; writable by admins
  only; PHI-scanned before every write.
- Immutable collections (assessments, versions, audit): insert-only.
- Every write emits an audit_events record (no clinical content in the audit detail).
Future engines/endpoints receive a ClinicalRepo, never the raw `db`.
"""

from __future__ import annotations
import uuid
from typing import Any
from datetime import datetime, timezone
from typing import Optional
from . import schema, integrity, phi_guard


class AccessDenied(PermissionError):
    pass


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ClinicalRepo:
    def __init__(self, db: Any, user: dict, is_admin: bool = False, actor: Optional[dict] = None) -> None:
        """`user` owns the data (every query is scoped to them). `actor` is who is acting when that is someone
        else: an admin starting or finalising an addendum (ADR-027). Audit and created_by/updated_by name the actor."""
        if not user or not user.get("user_id"):
            raise AccessDenied("authentication required")
        self.db, self.user, self.is_admin = db, user, is_admin
        self.uid = user["user_id"]
        self.actor = actor or user
        self.actor_id = self.actor["user_id"]

    # ---- guards ----
    def _check_collection(self, coll: str, write: bool) -> None:
        if coll in schema.TENANT_COLLECTIONS:
            return
        if coll in schema.KNOWLEDGE_COLLECTIONS:
            if write and not self.is_admin:
                raise AccessDenied("knowledge base is admin-write only")
            return
        raise AccessDenied(f"collection '{coll}' is not accessible via ClinicalRepo")

    def _scope(self, coll: str, query: Optional[dict]) -> dict:
        q = dict(query or {})
        if coll in schema.TENANT_COLLECTIONS:
            q["owner_id"] = self.uid  # overrides any caller-supplied owner_id
        return q

    async def _audit(self, action: str, coll: str, entity_id: Optional[str], detail: Optional[dict] = None) -> None:
        await self.db[schema.AUDIT_EVENTS].insert_one(
            {
                "id": str(uuid.uuid4()),
                "actor_id": self.actor_id,
                "action": action,
                "entity_type": coll,
                "entity_id": entity_id,
                "detail": detail,
                "created_at": _iso(),
            }
        )

    async def audit(self, action: str, coll: str, entity_id: Optional[str], detail: Optional[dict] = None) -> None:
        """Explicit domain audit event. Detail holds identifiers/states only — never clinical text."""
        await self._audit(action, coll, entity_id, detail)

    async def require_encounter(self, encounter_id: str) -> dict:
        # A removed draft is kept for audit but behaves as if it did not exist (ADR-031).
        enc = await self.db[schema.CLINICAL_ENCOUNTERS].find_one(
            {"id": encounter_id, "owner_id": self.uid, "deleted_at": None}, {"_id": 0}
        )
        if not enc:
            raise AccessDenied("encounter not found")  # same answer for missing / not yours
        return enc

    # ---- operations ----
    async def insert(self, coll: str, doc: dict) -> dict:
        self._check_collection(coll, write=True)
        doc = dict(doc)
        doc.setdefault("id", str(uuid.uuid4()))
        doc.setdefault("created_at", _iso())
        if coll in schema.TENANT_COLLECTIONS:
            doc["owner_id"] = self.uid
            doc.setdefault("created_by", self.actor_id)
        else:
            phi_guard.assert_no_phi(doc, await phi_guard.known_patient_identifiers(self.db))
        await integrity.validate_references(self.db, coll, doc)
        await self.db[coll].insert_one(dict(doc))
        await self._audit("create", coll, doc["id"])
        return doc

    async def find(
        self, coll: str, query: Optional[dict] = None, limit: int = 200, sort: Optional[list] = None, skip: int = 0
    ) -> list:
        self._check_collection(coll, write=False)
        cur = self.db[coll].find(self._scope(coll, query), {"_id": 0})
        if sort:
            cur = cur.sort(sort)
        return await cur.skip(skip).to_list(limit)

    async def count(self, coll: str, query: Optional[dict] = None) -> int:
        self._check_collection(coll, write=False)
        return await self.db[coll].count_documents(self._scope(coll, query))

    async def get(self, coll: str, doc_id: str) -> Optional[dict]:
        self._check_collection(coll, write=False)
        return await self.db[coll].find_one(self._scope(coll, {"id": doc_id}), {"_id": 0})

    async def update(self, coll: str, doc_id: str, changes: dict) -> bool:
        self._check_collection(coll, write=True)
        if coll in schema.IMMUTABLE_COLLECTIONS:
            raise AccessDenied(f"'{coll}' is immutable; insert a new version instead")
        changes = {k: v for k, v in changes.items() if k not in ("id", "owner_id", "created_by", "created_at")}
        current = await self.get(coll, doc_id)
        if not current:
            raise AccessDenied("not found")
        merged = {**current, **changes}
        if coll in schema.KNOWLEDGE_COLLECTIONS:
            phi_guard.assert_no_phi(merged, await phi_guard.known_patient_identifiers(self.db))
        await integrity.validate_references(self.db, coll, merged)
        changes["updated_at"], changes["updated_by"] = _iso(), self.actor_id
        res = await self.db[coll].update_one(self._scope(coll, {"id": doc_id}), {"$set": changes})
        await self._audit("update", coll, doc_id)
        return res.matched_count == 1

    async def update_if(
        self, coll: str, doc_id: str, expected: dict, changes: dict, push: Optional[dict] = None
    ) -> Optional[dict]:
        """Atomic conditional update: applies only while the document still matches `expected` (a Mongo filter).
        Returns the updated document, or None when it no longer matches. For state changes, where a
        read-then-write could act on a stale state."""
        self._check_collection(coll, write=True)
        if coll in schema.IMMUTABLE_COLLECTIONS or coll in schema.KNOWLEDGE_COLLECTIONS:
            raise AccessDenied(f"'{coll}' does not support conditional updates")
        changes = {k: v for k, v in changes.items() if k not in ("id", "owner_id", "created_by", "created_at")}
        changes["updated_at"], changes["updated_by"] = _iso(), self.actor_id
        op: dict = {"$set": changes}
        if push:
            op["$push"] = push
        doc = await self.db[coll].find_one_and_update(
            {**expected, **self._scope(coll, {"id": doc_id})}, op, projection={"_id": 0}, return_document=True
        )
        if doc:
            await self._audit("update", coll, doc_id)
        return doc

    async def delete(self, coll: str, doc_id: str) -> bool:
        self._check_collection(coll, write=True)
        if coll in schema.IMMUTABLE_COLLECTIONS:
            raise AccessDenied(f"'{coll}' is immutable")
        res = await self.db[coll].delete_one(self._scope(coll, {"id": doc_id}))
        if not res.deleted_count:
            raise AccessDenied("not found")
        await self._audit("delete", coll, doc_id)
        return True
