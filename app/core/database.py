"""MongoDB client and database handle (PyMongo Async API, ADR-019). The client connects lazily."""

from pymongo import AsyncMongoClient

from app.core.config import DB_NAME, MONGO_URL

client: AsyncMongoClient = AsyncMongoClient(MONGO_URL)
db = client[DB_NAME]
