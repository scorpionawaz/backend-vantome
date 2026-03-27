from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Any, Dict
from datetime import datetime, timezone
import random
import uuid
from bson import ObjectId
# Update your imports to include the new file
from operations import cloud_run, logging_ops, shell, projects
from database import services_collection, settings_collection, service_helper

app = FastAPI(title="CyberMedic AI API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Schemas ---

class Permissions(BaseModel):
    restartService: bool = False
    rollbackVersion: bool = False
    horizontalScaling: bool = False

class ServiceCreate(BaseModel):
    microserviceName: str
    gcpProject: Optional[str] = None
    agentName: str
    activityWindow: Optional[str] = "24/7"
    startTime: Optional[str] = None
    endTime: Optional[str] = None
    operationMode: Optional[str] = "observation"
    permissions: Optional[Permissions] = Permissions()
    dependencyAgentId: Optional[str] = None
    dependencyNote: Optional[str] = None
    notificationsEnabled: Optional[bool] = True
    email: Optional[str] = None
    restriction: Optional[str] = "No Restrictions"
    rawFileContent: Optional[str] = None 

class ServiceUpdate(BaseModel):
    agentName: Optional[str] = None
    activityWindow: Optional[str] = None
    startTime: Optional[str] = None
    endTime: Optional[str] = None
    operationMode: Optional[str] = None
    permissions: Optional[Permissions] = None
    notificationsEnabled: Optional[bool] = None
    email: Optional[str] = None
    restriction: Optional[str] = None

class ServiceStatusUpdate(BaseModel):
    status: str

class SettingsCredentials(BaseModel):
    rawFileContent: str

# --- Routes ---

@app.get("/")
def root():
    return {"message": "CyberMedic AI Backend is running 🚀", "docs": "/docs"}

@app.get("/api/health")
def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}

# 1. Fetch ALL registered services
@app.get("/api/services")
async def get_services():
    services = []
    async for service in services_collection.find():
        services.append(service_helper(service))
    return {"success": True, "count": len(services), "data": services}

# 2. Fetch a SINGLE service by its MongoDB ID
@app.get("/api/services/{service_id}")
async def get_service(service_id: str):
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid ID format")
    
    service = await services_collection.find_one({"_id": ObjectId(service_id)})
    if service:
        return {"success": True, "data": service_helper(service)}
    raise HTTPException(status_code=404, detail="Service not found")

# 3. Register a NEW service (Generates agentId internally)
@app.post("/api/services", status_code=201)
async def register_service(payload: ServiceCreate):
    # Backend generation of Agent ID
    generated_agent_id = f"agent_{uuid.uuid4().hex[:8]}"

    # Fallback to global credentials if not provided
    raw_creds = payload.rawFileContent
    if not raw_creds:
        global_settings = await settings_collection.find_one({"type": "gcp_credentials"})
        if global_settings and "rawFileContent" in global_settings:
            raw_creds = global_settings["rawFileContent"]
        else:
            raise HTTPException(status_code=400, detail="No GCP credentials provided and no global credentials found.")

    new_service_data = {
        "microserviceName": payload.microserviceName,
        "gcpProject": payload.gcpProject,
        "agentName": payload.agentName,
        "activityWindow": payload.activityWindow,
        "startTime": payload.startTime if payload.activityWindow == "Custom Slot" else None,
        "endTime": payload.endTime if payload.activityWindow == "Custom Slot" else None,
        "operationMode": payload.operationMode,
        "permissions": payload.permissions.model_dump(),
        "agentId": generated_agent_id,
        "dependencyAgentId": payload.dependencyAgentId,
        "dependencyNote": payload.dependencyNote,
        "notifications": {
            "enabled": payload.notificationsEnabled,
            "email": payload.email,
            "restriction": payload.restriction,
        },
        "status": "Operational",
        "latency": f"{random.randint(10, 80)}",
        "registeredAt": datetime.now(timezone.utc).isoformat(),
        "rawFileContent": raw_creds
    }

    result = await services_collection.insert_one(new_service_data)
    created_service = await services_collection.find_one({"_id": result.inserted_id})
    
    return {
        "success": True,
        "message": f"Agent {payload.agentName} created successfully.",
        "data": service_helper(created_service),
    }

# 4. Fetch only the Service Account JSON for a specific Agent
@app.get("/api/services/credentials/{agent_id}")
async def get_agent_credentials(agent_id: str):
    service = await services_collection.find_one({"agentId": agent_id})
    if service and "rawFileContent" in service:
        return {"agentId": agent_id, "credentials": service["rawFileContent"]}
    raise HTTPException(status_code=404, detail="Credentials not found for this Agent ID")

# 5. Delete a service
@app.delete("/api/services/{service_id}")
async def delete_service(service_id: str):
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid ID format")

    delete_result = await services_collection.delete_one({"_id": ObjectId(service_id)})
    
    if delete_result.deleted_count == 1:
        return {"success": True, "message": "Service removed successfully."}
    
    raise HTTPException(status_code=404, detail="Service not found")

# 6. Update service configuration
@app.put("/api/services/{service_id}")
async def update_service(service_id: str, payload: ServiceUpdate):
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid ID format")

    update_data = {k: v for k, v in payload.model_dump().items() if v is not None}
    
    # Handle notifications grouping
    notifications_updates = {}
    if payload.notificationsEnabled is not None:
        notifications_updates["enabled"] = payload.notificationsEnabled
    if payload.email is not None:
        notifications_updates["email"] = payload.email
    if payload.restriction is not None:
        notifications_updates["restriction"] = payload.restriction
        
    if notifications_updates:
        # We need to update specific nested fields or merge
        # Since we use dict representation, easiest is to use dot notation for mongo or fetch and merge
        for key, value in notifications_updates.items():
            update_data[f"notifications.{key}"] = value
        for key in ["notificationsEnabled", "email", "restriction"]:
            update_data.pop(key, None)

    if "permissions" in update_data and update_data["permissions"]:
        permissions_dict = update_data["permissions"]
        for key, value in permissions_dict.items():
            update_data[f"permissions.{key}"] = value
        update_data.pop("permissions")

    if not update_data:
        return {"success": True, "message": "Nothing to update"}

    result = await services_collection.update_one(
        {"_id": ObjectId(service_id)},
        {"$set": update_data}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Service not found")
        
    updated_service = await services_collection.find_one({"_id": ObjectId(service_id)})
    return {"success": True, "message": "Service updated successfully.", "data": service_helper(updated_service)}

# 7. Toggle Status
@app.patch("/api/services/{service_id}/status")
async def update_service_status(service_id: str, payload: ServiceStatusUpdate):
    if not ObjectId.is_valid(service_id):
        raise HTTPException(status_code=400, detail="Invalid ID format")
        
    result = await services_collection.update_one(
        {"_id": ObjectId(service_id)},
        {"$set": {"status": payload.status}}
    )
    
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Service not found")
        
    return {"success": True, "message": f"Service status updated to {payload.status}."}

# ==========================================
# --- NEW: GCP Agentic Operations Routes ---
# ==========================================

# Internal helper to fetch credentials for GCP operations
async def _fetch_gcp_creds_for_agent(agent_id: str) -> dict:
    service = await services_collection.find_one({"agentId": agent_id})
    if not service or "rawFileContent" not in service or not service["rawFileContent"]:
        raise HTTPException(status_code=404, detail="GCP Credentials not found for this Agent")
    return service["rawFileContent"]

@app.get("/api/gcp/{agent_id}/services")
async def list_gcp_services(agent_id: str, project_id: str, location: str = "us-central1"):
    """Lists all Cloud Run services for the GCP project associated with this Agent."""
    cred_dict = await _fetch_gcp_creds_for_agent(agent_id)
    try:
        services = cloud_run.list_cloud_run_services(cred_dict, project_id, location)
        return {"success": True, "data": services}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/gcp/{agent_id}/logs")
async def get_gcp_logs(agent_id: str, project_id: str, service_name: str, only_errors: bool = False, limit: int = 10):
    """Fetches logs for a specific Cloud Run microservice."""
    cred_dict = await _fetch_gcp_creds_for_agent(agent_id)
    try:
        logs = logging_ops.fetch_logs(cred_dict, project_id, service_name, only_errors, limit)
        return {"success": True, "data": logs}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/gcp/{agent_id}/scale")
async def scale_service(agent_id: str, full_service_name: str, min_instances: int, max_instances: int):
    """Horizontally scales a Cloud Run microservice."""
    cred_dict = await _fetch_gcp_creds_for_agent(agent_id)
    try:
        result = cloud_run.scale_horizontal(cred_dict, full_service_name, min_instances, max_instances)
        return {"success": True, "message": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/gcp/{agent_id}/shell")
async def execute_gcp_shell(agent_id: str, command: str):
    """Acts as a dynamic GCP shell for the Agent to execute custom commands."""
    cred_dict = await _fetch_gcp_creds_for_agent(agent_id)
    try:
        result = shell.execute_gcp_command(cred_dict, command)
        return {"success": True, "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@app.get("/api/gcp/{agent_id}/projects")
async def get_accessible_projects(agent_id: str):
    """Lists all GCP projects the Agent's service account can manage."""
    cred_dict = await _fetch_gcp_creds_for_agent(agent_id)
    try:
        projects_list = projects.list_accessible_projects(cred_dict)
        return {"success": True, "count": len(projects_list), "data": projects_list}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ==========================================
# --- NEW: Global Settings & GCP Routes ---
# ==========================================

@app.post("/api/settings/credentials")
async def save_global_credentials(payload: SettingsCredentials):
    """Saves or updates global GCP credentials for the user."""
    await settings_collection.update_one(
        {"type": "gcp_credentials"},
        {"$set": {"rawFileContent": payload.rawFileContent}},
        upsert=True
    )
    return {"success": True, "message": "Global credentials saved."}

@app.get("/api/settings/credentials")
async def check_global_credentials():
    """Checks if global credentials exist."""
    settings = await settings_collection.find_one({"type": "gcp_credentials"})
    if settings and "rawFileContent" in settings and settings["rawFileContent"]:
        return {"success": True, "hasCredentials": True}
    return {"success": True, "hasCredentials": False}

@app.get("/api/gcp/global/projects")
async def get_global_projects():
    """Lists all GCP projects the global service account can manage."""
    settings = await settings_collection.find_one({"type": "gcp_credentials"})
    if not settings or "rawFileContent" not in settings:
        raise HTTPException(status_code=404, detail="Global GCP Credentials not found")
    
    try:
        projects_list = projects.list_accessible_projects(settings["rawFileContent"])
        return {"success": True, "count": len(projects_list), "data": projects_list}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/gcp/global/services")
async def get_global_services(project_id: str, location: str = "us-central1"):
    """Lists all Cloud Run services for a specific project using global credentials."""
    settings = await settings_collection.find_one({"type": "gcp_credentials"})
    if not settings or "rawFileContent" not in settings:
        raise HTTPException(status_code=404, detail="Global GCP Credentials not found")
        
    try:
        services = cloud_run.list_cloud_run_services(settings["rawFileContent"], project_id, location)
        return {"success": True, "data": services}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))