import asyncio
import binascii
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
load_dotenv()

import secrets
import time
import requests
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uvicorn
from bson import ObjectId
from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from vantome.agent import Vantome
from database import (
    accounts_collection,
    agents_collection,
    database,
    serialize_mongo_doc,
    users_collection,
    github_auth_collection,
)

app = FastAPI(title="CyberMedic Auth API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

AUTH_SECRET = os.getenv("AUTH_SECRET", "change-me-in-production")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "86400"))
GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "178c6fc778ccc68e1d6a")
GITHUB_DEVICE_CODE_URL = "https://github.com/login/device/code"
GITHUB_ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
github_device_challenges: Dict[str, Dict[str, Any]] = {}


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


class ServiceCreatePayload(BaseModel):
    userId: str
    gcpProject: str
    gcpLocation: str = "asia-south1"
    microserviceName: str
    agentName: Optional[str] = ""
    activityWindow: Optional[str] = "24/7"
    startTime: Optional[str] = "09:00"
    endTime: Optional[str] = "17:00"
    operationMode: Optional[str] = "observation"
    permissions: Dict[str, bool] = {
        "restartService": False,
        "rollbackVersion": False,
        "horizontalScaling": False,
    }
    dependencyAgentId: Optional[str] = ""
    dependencyNote: Optional[str] = ""
    notificationsEnabled: bool = True
    email: Optional[str] = ""
    contactNumber: Optional[str] = ""
    restriction: Optional[str] = "No Restrictions"
    selfHealingEnabled: bool = False


class ServiceUpdatePayload(BaseModel):
    gcpProject: Optional[str] = None
    gcpLocation: Optional[str] = None
    microserviceName: Optional[str] = None
    agentName: Optional[str] = None
    activityWindow: Optional[str] = None
    startTime: Optional[str] = None
    endTime: Optional[str] = None
    operationMode: Optional[str] = None
    permissions: Optional[Dict[str, bool]] = None
    dependencyAgentId: Optional[str] = None
    dependencyNote: Optional[str] = None
    notificationsEnabled: Optional[bool] = None
    email: Optional[str] = None
    contactNumber: Optional[str] = None
    restriction: Optional[str] = None


class ServiceStatusPayload(BaseModel):
    status: str


def _normalize_service_name(name: str) -> str:
    if not isinstance(name, str):
        return name
    cleaned = name.strip()
    if "/services/" in cleaned:
        return cleaned.split("/services/")[-1].strip()
    return cleaned


def _serialize_service_doc(document: Dict[str, Any]) -> Dict[str, Any]:
    item = serialize_mongo_doc(document)
    return {
        "id": item.get("_id"),
        "userId": item.get("userId"),
        "agentId": item.get("agentId"),
        "agentName": item.get("agentName"),
        "gcpProject": item.get("gcpProject"),
        "gcpLocation": item.get("gcpLocation"),
        "microserviceName": item.get("microserviceName"),
        "activityWindow": item.get("activityWindow"),
        "startTime": item.get("startTime"),
        "endTime": item.get("endTime"),
        "operationMode": item.get("operationMode"),
        "permissions": item.get("permissions", {}),
        "dependencyAgentId": item.get("dependencyAgentId", ""),
        "dependencyNote": item.get("dependencyNote", ""),
        "notifications": {
            "enabled": item.get("notificationsEnabled", True),
            "email": item.get("email", ""),
            "contactNumber": item.get("contactNumber", ""),
            "restriction": item.get("restriction", "No Restrictions"),
        },
        "selfHealingEnabled": item.get("selfHealingEnabled", False),
        "status": item.get("status", "Operational"),
        "latency": item.get("latency", "32ms"),
        "registeredAt": item.get("registeredAt"),
        "updatedAt": item.get("updatedAt"),
        "repoUrl": item.get("repoUrl") or (item.get("githubRepo") or {}).get("repo_url"),
        "githubRepo": item.get("githubRepo"),
        "deployedUrl": item.get("deployedUrl") or "",
        "consoleUrl": item.get("consoleUrl") or "",
        "credentialsJson": item.get("credentialsJson", {}),
        "credentialsRawContent": item.get("credentialsRawContent", ""),
    }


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


def _authenticated_user_id(authorization: Optional[str]) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")

    token = authorization[7:]
    try:
        payload_b64, signature = token.split(".", 1)
        expected = hmac.new(
            AUTH_SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        payload = json.loads(_b64url_decode(payload_b64))
    except (ValueError, KeyError, json.JSONDecodeError, UnicodeDecodeError, binascii.Error):
        raise HTTPException(status_code=401, detail="Invalid access token")

    if not hmac.compare_digest(signature, expected) or payload.get("exp", 0) < int(time.time()):
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=401, detail="Invalid access token subject")
    return user_id


def _github_request(method: str, url: str, **kwargs: Any) -> requests.Response:
    try:
        return requests.request(method, url, timeout=10, **kwargs)
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"GitHub request failed: {exc}")


@app.post("/api/github/device/start")
async def start_github_device_flow(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    user_id = _authenticated_user_id(authorization)
    existing = await github_auth_collection.find_one({"userId": user_id})
    if existing and existing.get("accessToken"):
        response = _github_request(
            "GET",
            GITHUB_USER_URL,
            headers={
                "Authorization": f"token {existing['accessToken']}",
                "Accept": "application/vnd.github+json",
            },
        )
        if response.ok:
            return {
                "status": "complete",
                "githubLogin": response.json().get("login", existing.get("login", "")),
            }

    response = _github_request(
        "POST",
        GITHUB_DEVICE_CODE_URL,
        data={"client_id": GITHUB_CLIENT_ID, "scope": "repo"},
        headers={"Accept": "application/json"},
    )
    if not response.ok:
        detail = "GitHub could not start device authorization"
        try:
            error_data = response.json()
            detail = error_data.get("error_description") or error_data.get("error") or detail
        except (json.JSONDecodeError, ValueError):
            pass
        raise HTTPException(status_code=502, detail=detail)
    data = response.json()
    required = ("device_code", "user_code")
    if any(not data.get(key) for key in required):
        raise HTTPException(status_code=502, detail="GitHub returned an incomplete device authorization response")

    github_device_challenges[user_id] = {
        "deviceCode": data["device_code"],
        "interval": int(data.get("interval", 5)),
        "expiresAt": time.time() + int(data.get("expires_in", 900)),
    }
    return {
        "status": "pending",
        "userCode": data["user_code"],
        "verificationUri": data.get("verification_uri", "https://github.com/login/device"),
        "retryAfter": int(data.get("interval", 5)),
        "expiresIn": int(data.get("expires_in", 900)),
    }


@app.post("/api/github/device/poll")
async def poll_github_device_flow(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    user_id = _authenticated_user_id(authorization)
    challenge = github_device_challenges.get(user_id)
    if not challenge:
        return {"status": "expired"}
    if time.time() >= challenge["expiresAt"]:
        github_device_challenges.pop(user_id, None)
        return {"status": "expired"}

    response = _github_request(
        "POST",
        GITHUB_ACCESS_TOKEN_URL,
        data={
            "client_id": GITHUB_CLIENT_ID,
            "device_code": challenge["deviceCode"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
        headers={"Accept": "application/json"},
    )
    if not response.ok:
        raise HTTPException(status_code=502, detail="GitHub authorization polling failed")
    data = response.json()
    access_token = data.get("access_token")
    if not access_token:
        error = data.get("error")
        if error == "authorization_pending":
            return {"status": "pending"}
        if error == "slow_down":
            challenge["interval"] += 5
            return {"status": "pending", "retryAfter": challenge["interval"]}
        github_device_challenges.pop(user_id, None)
        return {"status": "denied" if error == "access_denied" else "expired"}

    profile = _github_request(
        "GET",
        GITHUB_USER_URL,
        headers={
            "Authorization": f"token {access_token}",
            "Accept": "application/vnd.github+json",
        },
    )
    if not profile.ok:
        raise HTTPException(status_code=502, detail="GitHub authorization succeeded but profile lookup failed")

    profile_data = profile.json()
    await github_auth_collection.update_one(
        {"userId": user_id},
        {"$set": {
            "userId": user_id,
            "accessToken": access_token,
            "login": profile_data.get("login", ""),
            "githubUserId": profile_data.get("id"),
            "connectedAt": datetime.now(timezone.utc).isoformat(),
        }},
        upsert=True,
    )
    github_device_challenges.pop(user_id, None)
    return {"status": "complete", "githubLogin": profile_data.get("login", "")}


@app.on_event("startup")
async def startup_indexes() -> None:
    await users_collection.create_index("email", unique=True)
    await accounts_collection.create_index([("userId", 1)])
    await agents_collection.create_index([("userId", 1)])
    await agents_collection.create_index([("agentId", 1)], unique=True)
    # Retire old collection name as requested.
    await database.drop_collection("services")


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


@app.post("/api/services")
async def register_service(payload: ServiceCreatePayload) -> Dict[str, Any]:
    if not ObjectId.is_valid(payload.userId):
        raise HTTPException(status_code=400, detail="Invalid user id")

    user = await users_collection.find_one({"_id": ObjectId(payload.userId)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    account = await accounts_collection.find_one(
        {"userId": payload.userId, "rawFileContent": {"$ne": ""}},
        sort=[("createdAt", -1)],
    )
    if not account or not account.get("credentials"):
        raise HTTPException(status_code=404, detail="GCP credentials not found for this user")

    now = datetime.now(timezone.utc).isoformat()
    random_tag = secrets.token_hex(3)
    cleaned_agent_name = (payload.agentName or "nexus").strip().lower().replace(" ", "-")
    agent_id = f"{cleaned_agent_name}-{random_tag}"

    service_doc = {
        "userId": payload.userId,
        "agentId": agent_id,
        "agentName": (payload.agentName or "Nexus").strip() or "Nexus",
        "gcpProject": payload.gcpProject,
        "gcpLocation": payload.gcpLocation,
        "microserviceName": _normalize_service_name(payload.microserviceName),
        "activityWindow": payload.activityWindow,
        "startTime": payload.startTime,
        "endTime": payload.endTime,
        "operationMode": payload.operationMode,
        "permissions": payload.permissions,
        "dependencyAgentId": (payload.dependencyAgentId or "").strip(),
        "dependencyNote": (payload.dependencyNote or "").strip(),
        "notificationsEnabled": payload.notificationsEnabled,
        "email": (payload.email or "").strip(),
        "contactNumber": (payload.contactNumber or "").strip(),
        "restriction": (payload.restriction or "No Restrictions").strip(),
        "selfHealingEnabled": payload.selfHealingEnabled,
        "status": "Operational",
        "latency": "32ms",
        "registeredAt": now,
        "updatedAt": now,
        # Store credentials.json content for every agent (intentionally redundant).
        "credentialsJson": account.get("credentials", {}),
        "credentialsRawContent": account.get("rawFileContent", ""),
    }

    result = await agents_collection.insert_one(service_doc)
    created = await agents_collection.find_one({"_id": result.inserted_id})
    return {
        "success": True,
        "message": "Agent registered successfully",
        "data": _serialize_service_doc(created),
    }


@app.get("/api/services")
async def list_services(user_id: Optional[str] = None) -> Dict[str, Any]:
    query: Dict[str, Any] = {}
    if user_id:
        if not ObjectId.is_valid(user_id):
            raise HTTPException(status_code=400, detail="Invalid user id")
        query["userId"] = user_id

    services = []
    cursor = agents_collection.find(query).sort("registeredAt", -1)
    async for item in cursor:
        services.append(_serialize_service_doc(item))

    return {"success": True, "count": len(services), "data": services}


@app.put("/api/services/{service_id}")
async def update_service(service_id: str, payload: ServiceUpdatePayload) -> Dict[str, Any]:
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid service id")

    existing = await agents_collection.find_one({"_id": ObjectId(service_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Agent not found")

    updates = payload.model_dump(exclude_unset=True)
    # Keep assignment immutable once agent is created.
    updates.pop("gcpProject", None)
    updates.pop("microserviceName", None)
    normalized_updates: Dict[str, Any] = {}
    for key, value in updates.items():
        if key in {"email", "contactNumber", "restriction", "dependencyAgentId", "dependencyNote", "agentName"}:
            normalized_updates[key] = (value or "").strip() if isinstance(value, str) else value
        elif key == "microserviceName" and isinstance(value, str):
            normalized_updates[key] = _normalize_service_name(value)
        else:
            normalized_updates[key] = value

    normalized_updates["updatedAt"] = datetime.now(timezone.utc).isoformat()

    await agents_collection.update_one(
        {"_id": ObjectId(service_id)},
        {"$set": normalized_updates},
    )
    updated = await agents_collection.find_one({"_id": ObjectId(service_id)})
    return {"success": True, "message": "Agent updated successfully", "data": _serialize_service_doc(updated)}


@app.patch("/api/services/{service_id}/status")
async def update_service_status(service_id: str, payload: ServiceStatusPayload) -> Dict[str, Any]:
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid service id")

    existing = await agents_collection.find_one({"_id": ObjectId(service_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Agent not found")

    await agents_collection.update_one(
        {"_id": ObjectId(service_id)},
        {"$set": {"status": payload.status, "updatedAt": datetime.now(timezone.utc).isoformat()}},
    )
    updated = await agents_collection.find_one({"_id": ObjectId(service_id)})
    return {"success": True, "message": "Agent status updated", "data": _serialize_service_doc(updated)}


@app.delete("/api/services/{service_id}")
async def delete_service(service_id: str) -> Dict[str, Any]:
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid service id")

    result = await agents_collection.delete_one({"_id": ObjectId(service_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Agent not found")

    return {"success": True, "message": "Agent deleted successfully"}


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
    # Run in thread pool to avoid blocking the async event loop
    try:
        projects = await asyncio.to_thread(list_accessible_projects, account["credentials"])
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

    # Run in thread pool to avoid blocking the async event loop
    try:
        services = await asyncio.to_thread(list_cloud_run_services, account["credentials"], project_id, location)
        return {"success": True, "data": services}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch Cloud Run services: {str(e)}")


from operations.aggregator import get_agent_observation_state
from operations.cloud_build import get_service_github_repo
from operations.cloud_run import get_cloud_run_service_details
from operations.self_healing import trigger_self_healing

@app.get("/api/agents/{agent_id}/repo")
async def get_agent_repo(agent_id: str) -> Dict[str, Any]:
    """Fetch the linked GitHub repository details for an agent."""
    query = {"agentId": agent_id}
    if ObjectId.is_valid(agent_id):
        query = {"$or": [{"agentId": agent_id}, {"_id": ObjectId(agent_id)}]}

    agent = await agents_collection.find_one(query)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.get("githubRepo"):
        return {"success": True, "data": agent["githubRepo"]}

    project_id = agent.get("gcpProject")
    service_name = agent.get("microserviceName")
    creds = agent.get("credentialsJson")
    if not creds and agent.get("credentialsRawContent"):
        try:
            creds = json.loads(agent.get("credentialsRawContent"))
        except Exception:
            pass

    if not creds or not project_id or not service_name:
        raise HTTPException(status_code=400, detail="Agent missing GCP configuration")

    repo_info = await asyncio.to_thread(get_service_github_repo, creds, project_id, service_name)
    if repo_info:
        await agents_collection.update_one(
            {"_id": agent["_id"]},
            {"$set": {"githubRepo": repo_info, "repoUrl": repo_info.get("repo_url")}}
        )
        return {"success": True, "data": repo_info}

    return {"success": False, "message": "No linked repository trigger found", "data": None}


@app.get("/api/agents/{agent_id}/urls")
async def get_agent_urls(agent_id: str) -> Dict[str, Any]:
    """Returns the live deployed URL and GCP Console URL for an agent's microservice."""
    query = {"agentId": agent_id}
    if ObjectId.is_valid(agent_id):
        query = {"$or": [{"agentId": agent_id}, {"_id": ObjectId(agent_id)}]}

    agent = await agents_collection.find_one(query)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    deployed_url = agent.get("deployedUrl")
    console_url = agent.get("consoleUrl")
    if not deployed_url:
        project_id = agent.get("gcpProject")
        service_name = agent.get("microserviceName")
        location = agent.get("gcpLocation") or "asia-south1"
        creds = agent.get("credentialsJson")
        if not creds and agent.get("credentialsRawContent"):
            try:
                creds = json.loads(agent.get("credentialsRawContent"))
            except Exception:
                pass
        if creds and project_id and service_name:
            details = await asyncio.to_thread(get_cloud_run_service_details, creds, project_id, location, service_name)
            if details and details.get("deployed_url"):
                deployed_url = details["deployed_url"]
                console_url = details["console_url"]
                await agents_collection.update_one(
                    {"_id": agent["_id"]},
                    {"$set": {"deployedUrl": deployed_url, "consoleUrl": console_url}}
                )

    return {
        "success": True,
        "data": {
            "deployed_url": deployed_url or "",
            "console_url": console_url or "",
            "service_name": agent.get("microserviceName"),
            "project_id": agent.get("gcpProject"),
            "location": agent.get("gcpLocation") or "asia-south1"
        }
    }


class SelfHealPayload(BaseModel):
    error_message: Optional[str] = ""
    github_url: Optional[str] = ""
    github_access_credentials: Optional[str] = ""


@app.post("/api/agents/{agent_id}/self-heal")
async def trigger_agent_self_heal(agent_id: str, payload: Optional[SelfHealPayload] = None) -> Dict[str, Any]:
    """Trigger automated self-healing for an agent's microservice."""
    query = {"agentId": agent_id}
    if ObjectId.is_valid(agent_id):
        query = {"$or": [{"agentId": agent_id}, {"_id": ObjectId(agent_id)}]}

    agent = await agents_collection.find_one(query)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    project_id = agent.get("gcpProject")
    service_name = agent.get("microserviceName")
    location = agent.get("gcpLocation") or "asia-south1"
    creds = agent.get("credentialsJson")
    if not creds and agent.get("credentialsRawContent"):
        try:
            creds = json.loads(agent.get("credentialsRawContent"))
        except Exception:
            pass

    if not creds or not project_id or not service_name:
        raise HTTPException(status_code=400, detail="Agent is missing required GCP configuration")

    error_msg = (payload.error_message if payload else "") or ""
    repo_url = (payload.github_url if payload else "") or agent.get("repoUrl") or (agent.get("githubRepo") or {}).get("repo_url") or ""
    token = (payload.github_access_credentials if payload else "") or ""

    result = await asyncio.to_thread(
        trigger_self_healing,
        cred_dict=creds,
        project_id=project_id,
        service_name=service_name,
        location=location,
        error_message=error_msg,
        github_url=repo_url,
        github_access_credentials=token,
        user_id=agent.get("userId"),
        email=agent.get("email", "")
    )
    return {"success": True, "data": result}



@app.get("/api/agents/{agent_id}/state")
async def get_agent_state(agent_id: str) -> Dict[str, Any]:
    """Combine metrics and error logs for a specific agent."""
    query = {"agentId": agent_id}
    if ObjectId.is_valid(agent_id):
        query = {"$or": [{"agentId": agent_id}, {"_id": ObjectId(agent_id)}]}

    agent = await agents_collection.find_one(query)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    project_id = agent.get("gcpProject")
    service_name = agent.get("microserviceName")
    creds = agent.get("credentialsJson")

    if not creds and agent.get("credentialsRawContent"):
        try:
            creds = json.loads(agent.get("credentialsRawContent"))
        except Exception:
            pass

    if not creds or not project_id or not service_name:
        raise HTTPException(
            status_code=400,
            detail="Agent is missing required GCP configuration (project, service, or credentials)."
        )

    # Resolve and cache linked GitHub repository
    repo_info = agent.get("githubRepo")
    if not repo_info:
        try:
            repo_info = await asyncio.to_thread(get_service_github_repo, creds, project_id, service_name)
            if repo_info:
                await agents_collection.update_one(
                    {"_id": agent["_id"]},
                    {"$set": {"githubRepo": repo_info, "repoUrl": repo_info.get("repo_url")}}
                )
        except Exception as e:
            print(f"Could not resolve GitHub repo: {e}")

    # Resolve and cache deployed Cloud Run service URL
    deployed_url = agent.get("deployedUrl")
    console_url = agent.get("consoleUrl")
    location = agent.get("gcpLocation") or "asia-south1"
    if not deployed_url:
        try:
            details = await asyncio.to_thread(get_cloud_run_service_details, creds, project_id, location, service_name)
            if details and details.get("deployed_url"):
                deployed_url = details["deployed_url"]
                console_url = details["console_url"]
                await agents_collection.update_one(
                    {"_id": agent["_id"]},
                    {"$set": {"deployedUrl": deployed_url, "consoleUrl": console_url}}
                )
        except Exception as e:
            print(f"Could not resolve Cloud Run service URL: {e}")

    # Run in thread pool to avoid blocking the async event loop
    try:
        state = await asyncio.to_thread(get_agent_observation_state, creds, project_id, service_name)
        if repo_info:
            state["github_repo"] = repo_info
        state["deployed_url"] = deployed_url or ""
        state["console_url"] = console_url or f"https://console.cloud.google.com/run/detail/{location}/{service_name.split('/')[-1]}/metrics?project={project_id}"
        return {
            "success": True,
            "agent_id": agent_id,
            "data": state
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Aggregation failed: {str(e)}")


from operations.logging_ops import stream_logs_generator

@app.get("/api/agents/{agent_id}/logs/stream")
async def get_agent_logs_stream(agent_id: str, only_errors: bool = False):
    """
    Server-Sent Events (SSE) streaming of Cloud Run logs for a specific agent.
    """
    query = {"agentId": agent_id}
    if ObjectId.is_valid(agent_id):
        query = {"$or": [{"agentId": agent_id}, {"_id": ObjectId(agent_id)}]}

    agent = await agents_collection.find_one(query)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    project_id = agent.get("gcpProject")
    service_name = agent.get("microserviceName")
    creds = agent.get("credentialsJson")
    
    if not creds and agent.get("credentialsRawContent"):
        try:
           creds = json.loads(agent.get("credentialsRawContent"))
        except Exception:
           pass

    if not creds or not project_id or not service_name:
        raise HTTPException(
            status_code=400,
            detail="Agent is missing required GCP configuration (project, service, or credentials)."
        )

    email = agent.get("email", "")

    return StreamingResponse(
        stream_logs_generator(creds, project_id, service_name, only_errors, email=email),
        media_type="text/event-stream"
    )




@app.websocket("/vantome-agent/")
@app.websocket("/vantome-agent")
@app.websocket("/vantome-agent/dashboard")
@app.websocket("/vantome-agent/{subpath:path}")
async def vantome_ws(websocket: WebSocket, subpath: Optional[str] = None):
    await websocket.accept()

    source = websocket.query_params.get("source") or subpath or "NativeApp"
    agent_id = websocket.query_params.get("agent_id") or "no"
    reason = websocket.query_params.get("reason") or "no"

    # 2. Initialize the Agent
    agent = Vantome(source=source, agent_id=agent_id)

    # 3. Start the Agent in the BACKGROUND (Non-blocking)
    agent_task = asyncio.create_task(agent.run())

    # Wait until Gemini Live session connects (up to 10 seconds)
    is_ready = await agent.wait_until_ready(timeout=10.0)
    if is_ready:
        if reason == "error":
            print("⚡ User calling support due to error. Triggering flow.")
            await agent.send_text("This is a system message: Service has crashed due to some technical issues. Prompt: Now tell user that a crash happened and immediate restart is required, and ask if you should proceed.")
        else:
            await agent.send_text("Say hello and introduce yourself as Vantome, the self-healing microservice agent.")
    else:
        print("⚠️ Gemini Live agent did not connect in time.")

    async def receive_from_browser():
        try:
            while True:
                message = await websocket.receive_json()
                msg_type = message.get("type")
                
                if msg_type == "audio":
                    b64_data = message.get("data")
                    if b64_data:
                        audio_bytes = base64.b64decode(b64_data)
                        await agent.send_audio(audio_bytes)
                        
                elif msg_type == "text":
                    user_text = message.get("data")
                    if user_text:
                        print(f"💬 Received user text message: {user_text}")
                        await agent.send_text(user_text)

                elif msg_type == "video":
                    # Video frames from webcam (optional)
                    pass
                    
        except WebSocketDisconnect:
            print("⚠️ Browser disconnected")
        except Exception as e:
            print(f"❌ Error receiving from browser: {e}")

    async def send_to_browser():
        try:
            while True:
                output = await agent.output_queue.get()

                if output.get("type") == "close":
                    print("🛑 Escalation triggered.")
                    await websocket.close()
                    return

                elif output.get("type") == "empid_call_escalation":
                    payload = output.get("data")
                    print(f"📤 Sending Web Escalation JSON: {payload}")
                    await websocket.send_json(payload)

                elif output.get("type") == "device_signal":
                    payload = output.get("data")
                    safe_payload = dict(payload) if hasattr(payload, 'items') else payload
                    print(f"🔌 Sending Device Control JSON to Frontend: {safe_payload}")
                    try:
                        await websocket.send_json({
                            "type": "device_signal",
                            "data": safe_payload
                        })
                    except Exception as e:
                        print(f"❌ Error sending device_signal via websocket: {e}")
                    
                else:
                    try:
                        await websocket.send_json(output)
                    except Exception as e:
                        print(f"❌ Error sending general json via websocket: {e}")

        except WebSocketDisconnect:
            pass
        except Exception as e:
            print(f"❌ Error in send_to_browser: {e}")

    receive_task = asyncio.create_task(receive_from_browser())
    send_task = asyncio.create_task(send_to_browser())

    try:
        # Wait for any of the tasks to finish (e.g. browser disconnected or agent closed)
        done, pending = await asyncio.wait(
            [agent_task, receive_task, send_task],
            return_when=asyncio.FIRST_COMPLETED
        )
    except Exception as e:
        print(f"Session Error: {e}")
    finally:
        agent_task.cancel()
        receive_task.cancel()
        send_task.cancel()
        print("🛑 Session ended")
if __name__ == "__main__":
    # "main:app" assumes your file is named main.py and your FastAPI instance is named app
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)