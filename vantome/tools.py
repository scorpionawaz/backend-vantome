import inspect
from typing import List, Optional
from google.genai import types
import requests
import json
import os

from send_general_mail import send_general_email
from operations.resources import get_container_resources as _get_container_resources
from operations.resources import update_container_resources as _update_container_resources
from operations.rollback import rollback_to_previous_revision as _rollback_service
from operations.revisions import roll_forward_to_latest_revision as _roll_forward_service
from operations.revisions import list_service_revisions as _list_service_revisions
from operations.metrics import get_god_mode_metrics as _get_service_metrics
from operations.logging_ops import fetch_logs as _fetch_logs
from operations.shell import execute_gcp_command as _execute_gcloud
from operations.cloud_build import get_service_github_repo as _get_service_github_repo
from operations.cloud_run import get_cloud_run_service_details as _get_cloud_run_service_details
from operations.self_healing import trigger_self_healing as _trigger_self_healing

from dotenv import load_dotenv
load_dotenv()

from typing import Dict, Any, Optional
# --- 1. The Registry System (Don't touch this often) ---
TOOL_FUNCTIONS = {}       # Stores the actual code to run
TOOL_DECLARATIONS = []    # Stores the schema for Gemini

# Shared GCP context — agent.py sets this before Gemini connects
_gcp_context = {}

def set_gcp_context(ctx: dict):
    """Called by agent.py to inject creds/project/service into tools."""
    global _gcp_context
    _gcp_context = ctx
    print(f"[Tools] GCP context set: project={ctx.get('project_id')}, service={ctx.get('service_name')}")

def python_type_to_genai_type(py_type) -> types.Schema:
    """Maps Python types to Gemini Schema objects."""
    # Handle Generics (List, Dict)
    origin = getattr(py_type, "__origin__", py_type)
    args = getattr(py_type, "__args__", [])

    if origin == str:
        return types.Schema(type=types.Type.STRING)
    elif origin == int:
        return types.Schema(type=types.Type.INTEGER)
    elif origin == float:
        return types.Schema(type=types.Type.NUMBER)
    elif origin == bool:
        return types.Schema(type=types.Type.BOOLEAN)
    
    elif origin == list:
        # Recursively handle the item type inside the list
        item_type = args[0] if args else str
        return types.Schema(
            type=types.Type.ARRAY,
            items=python_type_to_genai_type(item_type) 
        )
    
    elif origin == dict:
        return types.Schema(type=types.Type.OBJECT)
    
    else:
        return types.Schema(type=types.Type.STRING)
    
    
def register_tool(func):
    """Decorator to register a function as a Gemini Tool automatically."""
    
    # 1. Get function details
    func_name = func.__name__
    func_doc = func.__doc__ or "No description provided."
    signature = inspect.signature(func)
    
    # 2. Build the properties schema
    properties = {}
    required_params = []
    
    for param_name, param in signature.parameters.items():
        if param_name == 'self': continue 
        
        # --- THE FIX IS HERE ---
        # Don't wrap this in types.Schema(...) again!
        # The helper function already returns a types.Schema object.
        properties[param_name] = python_type_to_genai_type(param.annotation)
        # -----------------------
        
        # Mark as required if no default value
        if param.default == inspect.Parameter.empty:
            required_params.append(param_name)

    # 3. Create the Function Declaration object
    declaration = types.FunctionDeclaration(
        name=func_name,
        description=func_doc,
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties=properties,
            required=required_params
        )
    )

    # 4. Store them
    TOOL_DECLARATIONS.append(declaration)
    TOOL_FUNCTIONS[func_name] = func
    
    return func
    
# --- 2. Define Your Tools Below (Just write normal Python!) ---
# =============================================================================

@register_tool
def end_call():
    """
    Ends the current call or meeting immediately. 
    Use this tool when the user says "bye", "goodbye", "hang up", "end the call", 
    or indicates that the conversation is over.
    but this tool only called after agent or bot says bye then make a tool call or ask ill disconnect from now on then make this toll call of end call
    """
    print("TOOL EXECUTED: End Call initiated.")
    return {"status": "success", "action": "terminate_call"}


@register_tool
def send_update_email(updates: str):
    """
    CRITICAL: This tool MUST be called immediately after the Vantome Self-Healing 
    Microservices Agent performs ANY infrastructure action (e.g., deployment, scaling, 
    restarting a pod, rollbacks, or applying fixes). 
    
    This function sends a mandatory system notification summarizing the automated actions taken.
    The project name, microservice name, and email are automatically filled from the agent's profile.

    Args:
        updates (str): A detailed summary of the exact actions taken by the agent and explain in detail with previous history.
    """
    if not _gcp_context:
        return {'status': 'failed', 'error': 'No agent context loaded.'}

    project_name = _gcp_context["project_id"]
    microservice_name = _gcp_context["service_name"]
    email = _gcp_context["email"]

    if not email or "@" not in email:
        return {'status': 'failed', 'error': 'No default email found in agent profile.'}

    print(f"[Tools] Sending update email to {email} for {microservice_name}")

    try:
        response = send_general_email(
            email=email,
            project_name=project_name,
            microservice_name=microservice_name,
            updates=updates
        )
        return {'status': 'success', 'details': response, 'sent_to': email}
        
    except Exception as e:
        print(f"Error in sending Email: {e}")
        return {'status': 'failed', 'error': f"Error in sending Email: {str(e)}"}

# =============================================================================
# --- GCP Infrastructure Tools (credentials auto-filled from _gcp_context) ---
# =============================================================================

@register_tool
def get_container_resources():
    """
    Fetches the current CPU and Memory limits allocated to the Cloud Run container
    of this agent's service. No parameters needed — credentials are handled automatically.
    Use this when the user asks about current resources, CPU, memory, or before suggesting scaling.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _get_container_resources(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            _gcp_context.get("location", "asia-south1")
        )
        return result
    except Exception as e:
        print(f"Error in get_container_resources: {e}")
        return {"error": str(e)}


@register_tool
def update_container_resources(cpu_limit: str, memory_limit: str):
    """
    Updates the CPU and Memory limits of this agent's Cloud Run container and triggers a new deployment.
    Use this when the service needs more resources (e.g., after OOM errors or high CPU usage).
    Credentials and service details are handled automatically.

    Args:
        cpu_limit: The new CPU limit to allocate. Valid values: '1', '2', '4', '6', '8'.
        memory_limit: The new memory limit to allocate. Valid values: '128Mi', '256Mi', '512Mi', '1Gi', '2Gi', '4Gi', '8Gi'.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _update_container_resources(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            cpu_limit,
            memory_limit,
            _gcp_context.get("location", "asia-south1")
        )
        return {"status": "success", "message": result}
    except Exception as e:
        print(f"Error in update_container_resources: {e}")
        return {"error": str(e)}


@register_tool
def rollback_service():
    """
    Rolls back this agent's Cloud Run service to the previous stable revision.
    This shifts 100% of traffic to the last known good deployment.
    No parameters needed — credentials and service details are handled automatically.
    Use this when the current deployment is crashing, throwing runtime errors, or unhealthy.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _rollback_service(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            _gcp_context.get("location", "asia-south1")
        )
        return {"status": "success", "message": result}
    except Exception as e:
        print(f"Error in rollback_service: {e}")
        return {"error": str(e)}


@register_tool
def roll_forward_to_latest_revision():
    """
    Rolls forward this agent's Cloud Run service to the latest (newest) deployed revision,
    instantly shifting 100% of traffic to it.
    Use this when the user asks to roll forward, deploy the latest revision, activate recently deployed code, or undo a rollback.
    No parameters needed — credentials and service details are handled automatically.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _roll_forward_service(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            _gcp_context.get("location", "asia-south1")
        )
        return {"status": "success", "message": result}
    except Exception as e:
        print(f"Error in roll_forward_to_latest_revision: {e}")
        return {"error": str(e)}


@register_tool
def list_revisions(limit: int = 5):
    """
    Lists recent Cloud Run revisions for this service, including revision IDs, creation timestamps,
    current traffic percentage allocation, and which one is the latest deployed version.
    Use this when the user asks to check revisions, view recent deployments, or inspect traffic allocation.

    Args:
        limit: Maximum number of recent revisions to return (default: 5).
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _list_service_revisions(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            _gcp_context.get("location", "asia-south1"),
            limit
        )
        return {"revisions": result, "count": len(result)}
    except Exception as e:
        print(f"Error in list_revisions: {e}")
        return {"error": str(e)}


@register_tool
def get_service_metrics(minutes_ago: int = 5):
    """
    Fetches real-time performance metrics for this agent's Cloud Run service.
    Returns CPU usage, memory usage, active instances, request counts, latency, and network stats.
    Credentials and service details are handled automatically.

    Args:
        minutes_ago: How many minutes of recent data to fetch. Defaults to 5. Use higher values like 30 or 60 for broader trends.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _get_service_metrics(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            minutes_ago
        )
        return result
    except Exception as e:
        print(f"Error in get_service_metrics: {e}")
        return {"error": str(e)}


@register_tool
def fetch_recent_logs(only_errors: bool = False, limit: int = 20):
    """
    Fetches the most recent logs from this agent's Cloud Run service.
    Returns log entries with timestamp, severity, and payload.
    Credentials and service details are handled automatically.

    Args:
        only_errors: If True, only return ERROR and above severity logs. Defaults to False (all logs).
        limit: Maximum number of log entries to fetch. Defaults to 20. Keep low (10-20) for quick checks, use up to 50 for deeper investigation.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _fetch_logs(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"],
            only_errors,
            limit
        )
        return {"logs": result, "count": len(result)}
    except Exception as e:
        print(f"Error in fetch_recent_logs: {e}")
        return {"error": str(e)}


@register_tool
def run_gcloud_command(command: str):
    """
    Executes a gcloud CLI command against this agent's GCP project using authenticated credentials.
    Only 'gcloud' commands are permitted for security. Credentials are handled automatically.
    Use this for advanced operations not covered by other tools, such as:
    - Listing revisions: 'gcloud run revisions list --service=SERVICE --region=REGION'
    - Describing a service: 'gcloud run services describe SERVICE --region=REGION'
    - Viewing IAM policies: 'gcloud run services get-iam-policy SERVICE --region=REGION'
    - Setting environment variables: 'gcloud run services update SERVICE --region=REGION --set-env-vars KEY=VALUE'

    Args:
        command: The full gcloud command to execute. Must start with 'gcloud'. Example: 'gcloud run services describe my-service --region=asia-south1 --format=json'
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _execute_gcloud(
            _gcp_context["cred_dict"],
            command
        )
        return result
    except Exception as e:
        print(f"Error in run_gcloud_command: {e}")
        return {"error": str(e)}


@register_tool
def get_linked_github_repository():
    """
    Fetches the GitHub repository linked to this Cloud Run service via Cloud Build triggers.
    Returns the repository URL, repository name, owner, branch trigger, and Cloud Build trigger ID.
    Credentials and service details are handled automatically from the agent's context.
    Use this tool whenever the user asks for the source code, GitHub repository link, continuous deployment trigger, or where the code is hosted.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        result = _get_service_github_repo(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context["service_name"]
        )
        if not result:
            return {"status": "not_found", "message": "No linked GitHub repository or Cloud Build trigger found for this service."}
        return {"status": "success", "repository": result}
    except Exception as e:
        print(f"Error in get_linked_github_repository: {e}")
        return {"error": str(e)}


@register_tool
def get_deployed_service_url():
    """
    Fetches the live deployed HTTPS URL (the public running endpoint) and the Google Cloud Console URL for this Cloud Run microservice.
    Use this tool whenever the user asks for the deployed link, website link, service endpoint, or asks how to open/visit the running service.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        details = _get_cloud_run_service_details(
            _gcp_context["cred_dict"],
            _gcp_context["project_id"],
            _gcp_context.get("location", "asia-south1"),
            _gcp_context["service_name"]
        )
        return {"status": "success", "service_details": details}
    except Exception as e:
        print(f"Error in get_deployed_service_url: {e}")
        return {"error": str(e)}


@register_tool
def self_heal_microservice(error_message: str = "", github_url: str = ""):
    """
    Triggers the automated self-healing and code repair workflow for this Cloud Run microservice.
    Use this tool when the microservice is crashing, experiencing syntax or logical errors, 
    failing health checks, or throwing unhandled exceptions (e.g., ZeroDivisionError, 500 errors).
    
    It automatically obtains the microservice's linked GitHub repository, resolves the GitHub access credentials 
    from the database, extracts the error message/stack trace from Cloud Run logs (or uses the provided error_message), 
    and invokes the self-healing workflow to patch the code and repair the service.

    Args:
        error_message: Optional. The complete error output, stack trace, or crash message. If left empty, 
                       the tool automatically pulls the latest error logs from Cloud Logging for this service.
        github_url: Optional. The GitHub repository URL to fix. If left empty, automatically uses the 
                    repository linked to this Cloud Run microservice.
    """
    try:
        if not _gcp_context:
            return {"error": "No GCP context loaded for this agent"}
        
        result = _trigger_self_healing(
            cred_dict=_gcp_context["cred_dict"],
            project_id=_gcp_context["project_id"],
            service_name=_gcp_context["service_name"],
            location=_gcp_context.get("location", "asia-south1"),
            error_message=error_message,
            github_url=github_url,
            email=_gcp_context.get("email", "")
        )
        return result
    except Exception as e:
        print(f"Error in self_heal_microservice: {e}")
        return {"error": str(e)}


# --- 3. Export for the Agent ---
agent_tools = [types.Tool(function_declarations=TOOL_DECLARATIONS)]