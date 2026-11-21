import os
import re
import json
import logging
import requests
import pymongo
from typing import Dict, Any, Optional
from dotenv import load_dotenv

load_dotenv()

from operations.cloud_build import get_service_github_repo
from operations.logging_ops import fetch_logs
from send_general_mail import send_general_email

logger = logging.getLogger(__name__)

DEFAULT_FIX_URL = os.getenv(
    "SELF_HEALING_FIX_URL",
    "https://self-healer-559060975495.asia-south1.run.app/fix"
)

MONGODB_URI = os.getenv("MONGO_DETAILS") or os.getenv("MONGODB_URI") or "mongodb://localhost:27017"
MONGODB_DB = os.getenv("MONGO_DB_NAME") or os.getenv("MONGODB_DB") or "cybermedic_db"


def extract_github_owner_and_repo(url: str) -> tuple[Optional[str], Optional[str]]:
    """Extracts (owner, repo) from a GitHub URL."""
    if not url:
        return None, None
    clean = url.rstrip("/").removesuffix(".git")
    match = re.search(r"github\.com[/:]([^/]+)/([^/]+)", clean)
    if match:
        return match.group(1), match.group(2)
    return None, None


def get_github_access_token_sync(owner: Optional[str] = None, user_id: Optional[str] = None) -> Optional[str]:
    """
    Synchronously retrieves a GitHub access token from MongoDB.
    Order of resolution:
    1. Direct match on user_id in github_auth.
    2. Direct match on owner login (case-insensitive) in github_auth.
    3. Most recently updated token in github_auth.
    4. Environment variable fallback (GITHUB_ACCESS_TOKEN or GITHUB_PAT).
    """
    # 4. Check environment first as immediate override
    env_token = os.getenv("GITHUB_ACCESS_TOKEN") or os.getenv("GITHUB_PAT") or os.getenv("GITHUB_TOKEN")
    if env_token and env_token.strip():
        return env_token.strip()

    try:
        client = pymongo.MongoClient(MONGODB_URI, serverSelectionTimeoutMS=3000)
        db = client[MONGODB_DB]
        col = db["github_auth"]

        # 1. Search by user_id
        if user_id:
            doc = col.find_one({"userId": user_id, "accessToken": {"$exists": True, "$ne": ""}})
            if doc and doc.get("accessToken"):
                return doc["accessToken"]

        # 2. Search by owner login
        if owner:
            regex_pattern = f"^{re.escape(owner)}$"
            doc = col.find_one({
                "login": {"$regex": regex_pattern, "$options": "i"},
                "accessToken": {"$exists": True, "$ne": ""}
            })
            if doc and doc.get("accessToken"):
                return doc["accessToken"]

        # 3. Fallback to latest token in the collection
        latest_doc = col.find_one(
            {"accessToken": {"$exists": True, "$ne": ""}},
            sort=[("updatedAt", -1), ("createdAt", -1)]
        )
        if latest_doc and latest_doc.get("accessToken"):
            return latest_doc["accessToken"]

    except Exception as e:
        logger.warning(f"Error querying GitHub token from MongoDB: {e}")

    return None


def call_self_healing_service(
    github_url: str,
    github_access_credentials: str,
    error_message: str,
    fix_url: Optional[str] = None,
    timeout: int = 120
) -> Dict[str, Any]:
    """
    Invokes the automated self-healing fix service with the specified payload:
    {
      "github_url": "https://github.com/OWNER/REPOSITORY",
      "github_access_credentials": "github_pat_or_classic_pat",
      "error_message": "..."
    }
    """
    raw_url = fix_url or os.getenv("SELF_HEALING_FIX_URL") or DEFAULT_FIX_URL
    # Sanitize URL: strip accidental escaping backslashes, leading quotes, and slashes
    clean_url = str(raw_url).strip().strip("\"'").strip()
    while clean_url.startswith(("\\", "/")):
        clean_url = clean_url.lstrip("\\/").strip()

    if not clean_url.startswith("http://") and not clean_url.startswith("https://"):
        clean_url = "https://" + clean_url

    # Ensure /fix endpoint is appended if pointing to the service base domain
    if not clean_url.endswith("/fix"):
        clean_url = clean_url.rstrip("/") + "/fix"

    url = clean_url
    headers = {
        "Content-Type": "application/json",
        "ngrok-skip-browser-warning": "true",
        "User-Agent": "Vantome-Self-Healing-Agent/1.0",
    }

    payload = {
        "github_url": github_url,
        "github_access_credentials": github_access_credentials,
        "error_message": error_message,
    }

    logger.info(f"[Self-Healing] Sending fix request to {url} for {github_url}")

    try:
        response = requests.post(
            url,
            json=payload,
            headers=headers,
            timeout=timeout
        )

        content_type = response.headers.get("content-type", "")

        # Try to parse JSON response
        if "application/json" in content_type:
            data = response.json()
            return {
                "success": data.get("success", response.ok),
                "changed": data.get("changed", False),
                "repository": data.get("repository", github_url),
                "branch": data.get("branch", "main"),
                "summary": data.get("summary", "Self-healing fix completed."),
                "raw_response": data,
                "status_code": response.status_code
            }

        # Handle ngrok offline or non-JSON HTML error page
        if not response.ok or "text/html" in content_type:
            text = response.text[:300]
            if "ERR_NGROK" in text or "offline" in text.lower():
                return {
                    "success": False,
                    "changed": False,
                    "repository": github_url,
                    "branch": "main",
                    "summary": f"Self-healing ngrok endpoint is currently offline (ERR_NGROK). Service contacted at {url}.",
                    "status_code": response.status_code,
                    "endpoint_offline": True
                }
            return {
                "success": False,
                "changed": False,
                "repository": github_url,
                "branch": "main",
                "summary": f"Self-healing service returned HTTP {response.status_code}: {text}",
                "status_code": response.status_code
            }

        return {
            "success": True,
            "changed": False,
            "repository": github_url,
            "branch": "main",
            "summary": response.text[:200],
            "status_code": response.status_code
        }

    except requests.exceptions.Timeout:
        logger.warning(f"[Self-Healing] Request timed out after {timeout}s.")
        return {
            "success": False,
            "changed": False,
            "repository": github_url,
            "branch": "main",
            "summary": f"Self-healing fix request timed out after {timeout} seconds.",
            "error": "timeout"
        }
    except requests.exceptions.RequestException as e:
        logger.warning(f"[Self-Healing] Connection error: {e}")
        return {
            "success": False,
            "changed": False,
            "repository": github_url,
            "branch": "main",
            "summary": f"Could not connect to self-healing service at {url}: {str(e)}",
            "error": str(e)
        }


def trigger_self_healing(
    cred_dict: dict,
    project_id: str,
    service_name: str,
    location: str = "asia-south1",
    error_message: str = "",
    github_url: str = "",
    github_access_credentials: str = "",
    user_id: Optional[str] = None,
    email: str = ""
) -> Dict[str, Any]:
    """
    High-level self-healing orchestrator for a Cloud Run microservice.
    1. Resolves GitHub repo URL (auto-discovered from Cloud Build triggers if not passed).
    2. Resolves GitHub access token (retrieved from MongoDB credentials if not passed).
    3. Resolves error details (fetched from recent ERROR Cloud Logging if not passed).
    4. Submits payload to the fix endpoint.
    5. Sends system notification email if configured.
    """
    clean_service = service_name.split("/")[-1]

    # 1. Resolve GitHub URL
    resolved_repo = github_url
    owner = None
    if not resolved_repo:
        try:
            repo_info = get_service_github_repo(cred_dict, project_id, clean_service, location)
            if repo_info and repo_info.get("repo_url"):
                resolved_repo = repo_info["repo_url"]
                owner = repo_info.get("owner")
        except Exception as e:
            logger.warning(f"Failed to auto-resolve GitHub repo for {clean_service}: {e}")

    if not resolved_repo:
        return {
            "status": "failed",
            "error": f"No linked GitHub repository found for Cloud Run service '{clean_service}'. Please configure or specify github_url."
        }

    if not owner:
        owner, _ = extract_github_owner_and_repo(resolved_repo)

    # 2. Resolve GitHub Access Token
    resolved_token = github_access_credentials
    if not resolved_token:
        resolved_token = get_github_access_token_sync(owner=owner, user_id=user_id)

    if not resolved_token:
        return {
            "status": "failed",
            "error": f"No GitHub access token found for repository owner '{owner or 'unknown'}'. Please connect GitHub or provide a Personal Access Token."
        }

    # 3. Resolve Error Message
    resolved_error = (error_message or "").strip()
    if not resolved_error:
        try:
            logs = fetch_logs(cred_dict, project_id, clean_service, only_errors=True, limit=10)
            if logs:
                log_lines = []
                for entry in logs:
                    timestamp = entry.get("timestamp", "")
                    payload = entry.get("payload", "")
                    if isinstance(payload, dict):
                        payload_str = payload.get("message") or json.dumps(payload)
                    else:
                        payload_str = str(payload)
                    log_lines.append(f"[{timestamp}] {payload_str}")
                resolved_error = "\n".join(log_lines)
        except Exception as e:
            logger.warning(f"Failed to fetch error logs for {clean_service}: {e}")

    if not resolved_error:
        resolved_error = f"Automated self-healing triggered for unhealthy Cloud Run service: {clean_service}. High latency / health check failures detected."

    # 4. Call Fix Service
    result = call_self_healing_service(
        github_url=resolved_repo,
        github_access_credentials=resolved_token,
        error_message=resolved_error
    )

    # 5. Send notification email if configured
    if email and "@" in email:
        try:
            summary = result.get("summary", "Self-healing triggered.")
            send_general_email(
                email=email,
                project_name=project_id,
                microservice_name=clean_service,
                updates=f"[SELF-HEALING ACTION]\nRepository: {resolved_repo}\nResult: {summary}\n\nError Addressed:\n{resolved_error[:400]}"
            )
        except Exception as e:
            logger.warning(f"Failed to send self-healing notification email: {e}")

    return {
        "status": "success" if result.get("success") else ("offline" if result.get("endpoint_offline") else "completed"),
        "github_url": resolved_repo,
        "owner": owner,
        "error_summary": resolved_error[:250],
        "fix_result": result
    }
