"""Demo doctor, session token and sample patients (development only; see app/core/settings.py)."""

import uuid
from datetime import timedelta

from app.core.clock import iso, now_utc
from app.core.config import logger
from app.core.database import db

DEMO_EMAIL = "demo@medios.app"
DEMO_TOKEN = "medios-demo-session-token-2026"


async def seed_demo():
    """Idempotent demo doctor, session token and sample patients for QA/demo."""
    user = await db.users.find_one({"email": DEMO_EMAIL}, {"_id": 0})
    if not user:
        uid = "user_demodoctor01"
        await db.users.insert_one(
            {
                "user_id": uid,
                "email": DEMO_EMAIL,
                "name": "Dr. Demo Doctor",
                "picture": None,
                "onboarded": True,
                "role": "Doctor",
                "plan": "PRO",
                "profile": {
                    "specialization": "General Medicine",
                    "registration_number": "MCI-DEMO-2026",
                    "clinic": "MediOS Demo Hospital",
                    "documentation_style": "Formal",
                },
                "created_at": iso(),
            }
        )
        user = await db.users.find_one({"user_id": uid}, {"_id": 0})
    uid = user["user_id"]
    await db.user_sessions.update_one(
        {"session_token": DEMO_TOKEN},
        {
            "$set": {
                "session_token": DEMO_TOKEN,
                "user_id": uid,
                "created_at": iso(),
                "expires_at": now_utc() + timedelta(days=3650),
            }
        },
        upsert=True,
    )
    if await db.patients.count_documents({"owner_id": uid}) == 0:
        samples = [
            {
                "first_name": "Rahul",
                "last_name": "Kumar",
                "age": 35,
                "sex": "Male",
                "blood_group": "B+",
                "phone": "+91 98765 43210",
                "allergies": [],
            },
            {
                "first_name": "Priya",
                "last_name": "Sharma",
                "age": 28,
                "sex": "Female",
                "blood_group": "O+",
                "phone": "+91 91234 56780",
                "allergies": ["Penicillin"],
            },
            {
                "first_name": "Aarav",
                "last_name": "Mehta",
                "age": 4,
                "sex": "Male",
                "blood_group": "A+",
                "phone": "+91 90000 11122",
                "allergies": [],
            },
        ]
        for i, s in enumerate(samples):
            s.update(
                {
                    "id": str(uuid.uuid4()),
                    "owner_id": uid,
                    "patient_number": f"P{i + 1:05d}",
                    "mrn": f"MRN{i + 1:06d}",
                    "deleted_at": None,
                    "created_at": iso(),
                    "updated_at": iso(),
                }
            )
            await db.patients.insert_one(dict(s))
        logger.info("Seeded demo patients")
