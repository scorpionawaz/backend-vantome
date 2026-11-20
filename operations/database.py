import os
from pathlib import Path
from typing import Any, Dict

from bson import ObjectId
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

env_path = Path(__file__).resolve().parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
load_dotenv()

MONGODB_URI = os.getenv("MONGO_DETAILS") or os.getenv("MONGODB_URI") or "mongodb://localhost:27017"
MONGODB_DB = os.getenv("MONGO_DB_NAME") or os.getenv("MONGODB_DB") or "cybermedic_db"

client = AsyncIOMotorClient(MONGODB_URI)
database = client[MONGODB_DB]

users_collection = database["users"]
accounts_collection = database["accounts"]
agents_collection = database["agents"]
github_auth_collection = database["github_auth"]


def serialize_mongo_doc(document: Dict[str, Any]) -> Dict[str, Any]:
    if not document:
        return document

    serialized = dict(document)
    if "_id" in serialized and isinstance(serialized["_id"], ObjectId):
        serialized["_id"] = str(serialized["_id"])
    return serialized
