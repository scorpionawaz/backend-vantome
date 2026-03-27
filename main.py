import hashlib
import hmac
import json
import os
import secrets
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uvicorn
from bson import ObjectId
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr

from database import accounts_collection, serialize_mongo_doc, users_collection

app = FastAPI(title="CyberMedic Auth API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

AUTH_SECRET = os.getenv("AUTH_SECRET", "change-me-in-production")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "86400"))


class SignUpPayload(BaseModel):
    name: str
    email: EmailStr
    password: str


class SignInPayload(BaseModel):
    email: EmailStr
    password: str


class AccountCreatePayload(BaseModel):
    userId: str
    credentialName: Optional[str] = "Default Account"
    rawFileContent: str
    accountDetails: Optional[str] = None


def _b64url_encode(raw: bytes) -> str:
    return urlsafe_b64encode(raw).decode("utf-8").rstrip("=")


def _b64url_decode(raw: str) -> bytes:
    padded = raw + "=" * (-len(raw) % 4)
    return urlsafe_b64decode(padded.encode("utf-8"))


def _issue_access_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(AUTH_SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{signature}"


def _hash_password(password: str, salt: Optional[str] = None) -> str:
    pwd_salt = salt or secrets.token_hex(16)
    digest = hashlib.sha256(f"{pwd_salt}:{password}".encode("utf-8")).hexdigest()
    return f"{pwd_salt}${digest}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_digest = stored_hash.split("$", 1)
    except ValueError:
        return False

    calculated = _hash_password(password, salt).split("$", 1)[1]
    return hmac.compare_digest(calculated, expected_digest)


def _public_user(user_doc: Dict[str, Any]) -> Dict[str, Any]:
    item = serialize_mongo_doc(user_doc)
    return {
        "id": item.get("_id"),
        "name": item.get("name"),
        "email": item.get("email"),
        "createdAt": item.get("createdAt"),
    }


@app.on_event("startup")
async def startup_indexes() -> None:
    await users_collection.create_index("email", unique=True)
    await accounts_collection.create_index([("userId", 1)])


@app.get("/")
def root() -> Dict[str, str]:
    return {"message": "CyberMedic Auth API is running", "docs": "/docs"}


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.post("/api/auth/signup")
async def signup(payload: SignUpPayload) -> Dict[str, Any]:
    email = payload.email.lower().strip()

    existing_user = await users_collection.find_one({"email": email})
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")

    user_doc = {
        "name": payload.name.strip(),
        "email": email,
        "passwordHash": _hash_password(payload.password),
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }

    result = await users_collection.insert_one(user_doc)
    created = await users_collection.find_one({"_id": result.inserted_id})

    # Always create a starter account row so accounts data exists right after signup.
    await accounts_collection.insert_one(
        {
            "userId": str(result.inserted_id),
            "credentialName": "Default Account",
            "accountDetails": "",
            "rawFileContent": "",
            "credentials": {},
            "createdAt": datetime.now(timezone.utc).isoformat(),
        }
    )

    public_user = _public_user(created)
    access_token = _issue_access_token(public_user["id"], public_user["email"])

    return {
        "success": True,
        "message": "User created successfully",
        "data": public_user,
        "accessToken": access_token,
    }


@app.post("/api/auth/signin")
async def signin(payload: SignInPayload) -> Dict[str, Any]:
    email = payload.email.lower().strip()
    user = await users_collection.find_one({"email": email})

    if not user or not _verify_password(payload.password, user.get("passwordHash", "")):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    public_user = _public_user(user)
    access_token = _issue_access_token(public_user["id"], public_user["email"])

    return {
        "success": True,
        "message": "Sign in successful",
        "data": public_user,
        "accessToken": access_token,
    }


# Backward-compatible aliases used by existing frontend code.
@app.post("/api/auth/register")
async def register_alias(payload: SignUpPayload) -> Dict[str, Any]:
    return await signup(payload)


@app.post("/api/auth/login")
async def login_alias(payload: SignInPayload) -> Dict[str, Any]:
    return await signin(payload)


@app.get("/api/users/{user_id}")
async def get_user(user_id: str) -> Dict[str, Any]:
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user id")

    user = await users_collection.find_one({"_id": ObjectId(user_id)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return {"success": True, "data": _public_user(user)}


@app.post("/api/accounts")
async def create_account(payload: AccountCreatePayload) -> Dict[str, Any]:
    if not ObjectId.is_valid(payload.userId):
        raise HTTPException(status_code=400, detail="Invalid user id")

    user = await users_collection.find_one({"_id": ObjectId(payload.userId)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    normalized_json = payload.rawFileContent.strip()
    try:
        parsed_json = json.loads(normalized_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="credentials.json is not valid JSON")

    account_doc = {
        "userId": payload.userId,
        "credentialName": (payload.credentialName or "Default Account").strip(),
        "accountDetails": (payload.accountDetails or "").strip(),
        "rawFileContent": normalized_json,
        "credentials": parsed_json,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }

    # If a default placeholder account exists, update it instead of creating duplicates.
    existing_placeholder = await accounts_collection.find_one(
        {"userId": payload.userId, "rawFileContent": ""}
    )
    if existing_placeholder:
        await accounts_collection.update_one(
            {"_id": existing_placeholder["_id"]},
            {"$set": account_doc},
        )
        created = await accounts_collection.find_one({"_id": existing_placeholder["_id"]})
    else:
        result = await accounts_collection.insert_one(account_doc)
        created = await accounts_collection.find_one({"_id": result.inserted_id})

    return {
        "success": True,
        "message": "Account created successfully",
        "data": serialize_mongo_doc(created),
    }


@app.get("/api/accounts/{user_id}")
async def get_accounts(user_id: str) -> Dict[str, Any]:
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user id")

    accounts = []
    async for item in accounts_collection.find({"userId": user_id}):
        accounts.append(serialize_mongo_doc(item))

    return {"success": True, "count": len(accounts), "data": accounts}


# --- GCP Projects Fetching ---

from operations.projects import list_accessible_projects

@app.get("/api/projects/{user_id}")
async def get_projects(user_id: str) -> Dict[str, Any]:
    """Fetch active GCP projects for the user using their stored service account credentials."""
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user id")

    # Fetch the user's account containing the credentials
    account = await accounts_collection.find_one({"userId": user_id, "rawFileContent": {"$ne": ""}})
    if not account or not account.get("credentials"):
        raise HTTPException(status_code=404, detail="GCP credentials not found for this user.")

    # Use the credentials to fetch projects from GCP
    try:
        projects = list_accessible_projects(account["credentials"])
        return {
            "success": True, 
            "data": projects
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch GCP projects: {str(e)}")

from operations.cloud_run import list_cloud_run_services

@app.get("/api/projects/{user_id}/services")
async def get_services(user_id: str, project_id: str, location: str = "-") -> Dict[str, Any]:
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user id")

    account = await accounts_collection.find_one({"userId": user_id, "rawFileContent": {"$ne": ""}})
    if not account or not account.get("credentials"):
        raise HTTPException(status_code=404, detail="GCP credentials not found for this user.")

    try:
        services = list_cloud_run_services(account["credentials"], project_id, location)
        return {"success": True, "data": services}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch Cloud Run services: {str(e)}")




if __name__ == "__main__":
    # "main:app" assumes your file is named main.py and your FastAPI instance is named app
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)