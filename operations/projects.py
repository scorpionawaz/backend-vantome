from google.cloud import resourcemanager_v3
from .auth import get_gcp_credentials

def list_accessible_projects(cred_dict: dict):
    """Lists all active GCP projects the Service Account has access to."""
    credentials = get_gcp_credentials(cred_dict)
    
    # Initialize the Resource Manager client
    client = resourcemanager_v3.ProjectsClient(credentials=credentials)
    
    # We only want to see active projects, not ones pending deletion
    request = resourcemanager_v3.SearchProjectsRequest(query="state:ACTIVE")
    
    # Fetch the results
    page_result = client.search_projects(request=request)
    
    projects = []
    for project in page_result:
        projects.append({
            "project_id": project.project_id,
            "display_name": project.display_name,
            "state": project.state.name
        })
        
    return projects
