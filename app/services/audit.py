"""Audit trail writes."""

import uuid

from app.core.clock import iso
from app.core.database import db


async def log_audit(user, action, patient_id=None):
    try:
        await db.audit_logs.insert_one(
            {
                "id": str(uuid.uuid4()),
                "user_id": user["user_id"],
                "organization_id": user["user_id"],
                "patient_id": patient_id,
                "action": action,
                "timestamp": iso(),
            }
        )
    except Exception:
        pass
