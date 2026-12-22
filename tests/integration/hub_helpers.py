"""Shared helpers for the encounter hub integration tests (real API + Mongo; synthetic data only)."""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))  # real env vars win
API = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://127.0.0.1:8001").rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

NEURO_RESULTS = {
    "engine_version": "2.1",
    "localisation": {
        "levels": [{"level": "brainstem", "prob": 0.2}, {"level": "cerebrum", "prob": 0.7}],
        "sub": "mca_cortex",
        "low_confidence": False,
        "supporting": ["facial droop"],
    },
    "logics": [
        {
            "id": "stroke_type",
            "title": "Stroke type",
            "low_confidence": True,
            "ranked": [{"dx": "ischaemic_infarct", "prob": 0.61}, {"dx": "haemorrhage", "prob": 0.39}],
        }
    ],
    "next_tests": [{"source": "cerebrum", "tests": ["CT head", "MRI brain"]}],
}


class Doctor:
    """A synthetic signed-in user, created straight in the test database (real sign-in needs Google)."""

    def __init__(self, role: str = "Doctor") -> None:
        tag = uuid.uuid4().hex[:8]
        self.uid, self.token, self.name = f"user_synthetic_{tag}", f"tok_{uuid.uuid4().hex}", f"Dr Synthetic {tag}"
        mdb.users.insert_one(
            {
                "user_id": self.uid,
                "email": f"{self.uid}@synthetic.test",
                "name": self.name,
                "role": role,
                "onboarded": True,
            }
        )
        mdb.user_sessions.insert_one(
            {
                "session_token": self.token,
                "user_id": self.uid,
                "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
            }
        )

    def call(self, method: str, path: str, **kw) -> requests.Response:
        return requests.request(method, API + path, headers={"Authorization": f"Bearer {self.token}"}, timeout=90, **kw)

    def ok(self, method: str, path: str, status: int = 200, **kw) -> dict:
        r = self.call(method, path, **kw)
        assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r.json()

    def patient(self, **extra) -> str:
        body = {"first_name": "Synthia", "last_name": "Testcase", "age": 52, "sex": "Female", **extra}
        return self.ok("POST", "/patients", json=body)["id"]

    def encounter(self, pid: str | None, complaints: list | None = None, **extra) -> str:
        body = {
            "patient_id": pid,
            "setting": "OPD",
            "complaints": complaints if complaints is not None else [{"presentation_key": "chest_pain"}],
            **extra,
        }
        return self.ok("POST", "/clinical/encounters", 201, json=body)["id"]

    def no_medicines(self, eid: str) -> None:
        body = {"no_medicines": True, "general_instructions": []}
        r = self.call("PUT", f"/clinical/encounters/{eid}/prescription/plan", json=body)
        assert r.status_code in (200, 404), r.text  # 404 until the prescription routes exist

    def complete(self, eid: str) -> dict:
        """Completes an encounter whose prescription is already settled."""
        enc = self.ok("GET", f"/clinical/encounters/{eid}")["encounter"]
        if enc["status"] == "draft":
            self.ok("PATCH", f"/clinical/encounters/{eid}", json={"status": "in_progress"})
        return self.ok("PATCH", f"/clinical/encounters/{eid}", json={"status": "completed"})

    def wipe(self) -> None:
        """Removes everything this synthetic user owns, so tests leave the shared test database as they found it."""
        for coll in mdb.list_collection_names():
            mdb[coll].delete_many({"$or": [{"owner_id": self.uid}, {"actor_id": self.uid}, {"user_id": self.uid}]})


@contextmanager
def doctors(*roles: str):
    people = [Doctor(r) for r in roles]
    try:
        yield people
    finally:
        for p in people:
            p.wipe()
