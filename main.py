import asyncio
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
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uvicorn
from bson import ObjectId
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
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
        "status": item.get("status", "Operational"),
        "latency": item.get("latency", "32ms"),
        "registeredAt": item.get("registeredAt"),
        "updatedAt": item.get("updatedAt"),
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

    # Run in thread pool to avoid blocking the async event loop
    try:
        state = await asyncio.to_thread(get_agent_observation_state, creds, project_id, service_name)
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
        audio_chunk_count = 0
        try:
            while True:
                message = await websocket.receive_json()
                msg_type = message.get("type")
                
                if msg_type == "audio":
                    b64_data = message.get("data")
                    if b64_data:
                        audio_bytes = base64.b64decode(b64_data)
                        await agent.send_audio(audio_bytes)
                        audio_chunk_count += 1
                        if audio_chunk_count % 30 == 1:
                            print(f"🎤 Received mic audio chunk #{audio_chunk_count} ({len(audio_bytes)} bytes)")
                        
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