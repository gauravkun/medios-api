"""MediOS Clinical Intelligence — modular-monolith package (Part 2 scaffolding).

This package adds the clinical-intelligence FOUNDATION to the existing FastAPI +
MongoDB backend WITHOUT rebuilding it. It reuses existing `patients` and `users`
collections and the existing auth/owner_id isolation. It does NOT implement
clinical reasoning yet (that is Part 3+). See the frontend repo memory/ARCHITECTURE_PART2.md.
"""

from . import schema, models, engines, migrations, integrity, phi_guard, access  # noqa: F401

__all__ = ["schema", "models", "engines", "migrations", "integrity", "phi_guard", "access"]
