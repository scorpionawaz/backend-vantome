import logging
from google.cloud import resourcemanager_v3
from .auth import get_gcp_credentials

logger = logging.getLogger(__name__)

def list_accessible_projects(cred_dict: dict):
    """Lists all active GCP projects the Service Account has access to.
    
    Resilient implementation:
    1. Always extracts the project_id embedded in the service account credentials JSON.
    2. Attempts to discover additional projects or richer metadata via Resource Manager API.
    3. If Resource Manager API is disabled or permissions are restricted, safely falls back
       to the service account's own project without failing with a 500 error.
    """
    projects = []
    seen_ids = set()

    # 1. Base project: always present in every Google Cloud service account JSON
    default_proj = cred_dict.get("project_id")
    if default_proj:
        projects.append({
            "project_id": default_proj,
            "display_name": default_proj,
            "state": "ACTIVE"
        })
        seen_ids.add(default_proj)

    # 2. Try querying Resource Manager API to discover all accessible projects or display names
    try:
        credentials = get_gcp_credentials(cred_dict)
        client = resourcemanager_v3.ProjectsClient(credentials=credentials)
        request = resourcemanager_v3.SearchProjectsRequest(query="state:ACTIVE")
        page_result = client.search_projects(request=request)

        for project in page_result:
            if project.project_id not in seen_ids:
                projects.append({
                    "project_id": project.project_id,
                    "display_name": project.display_name or project.project_id,
                    "state": project.state.name
                })
                seen_ids.add(project.project_id)
            else:
                for p in projects:
                    if p["project_id"] == project.project_id and project.display_name:
                        p["display_name"] = project.display_name
    except Exception as e:
        logger.warning(
            f"Resource Manager search failed or is disabled ({e}). Falling back to service account project: {default_proj}"
        )

    return projects
