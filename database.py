import motor.motor_asyncio
import os
from bson import ObjectId
from dotenv import load_dotenv

# Load the variables from .env into the system environment
load_dotenv()

# Fetch the URL from the environment
MONGO_DETAILS = os.getenv("MONGO_DETAILS")

if not MONGO_DETAILS:
    raise ValueError("MONGO_DETAILS not found in .env file!")

client = motor.motor_asyncio.AsyncIOMotorClient(MONGO_DETAILS)
database = client.cybermedic_db
services_collection = database.get_collection("services")
settings_collection = database.get_collection("settings")

def service_helper(service) -> dict:
    return {
        "id": str(service["_id"]),
        **{k: v for k, v in service.items() if k != "_id"}
    }