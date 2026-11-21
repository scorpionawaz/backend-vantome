from google.cloud import run_v2
from .auth import get_gcp_credentials

def list_cloud_run_services(cred_dict: dict, project_id: str, location: str):
    credentials = get_gcp_credentials(cred_dict)
    client = run_v2.ServicesClient(credentials=credentials)
    parent = f"projects/{project_id}/locations/{location}"
    
    page_result = client.list_services(request=run_v2.ListServicesRequest(parent=parent))
    return [{"name": service.name, "uri": service.uri} for service in page_result]

def scale_horizontal(cred_dict: dict, full_service_name: str, min_instances: int, max_instances: int):
    credentials = get_gcp_credentials(cred_dict)
    client = run_v2.ServicesClient(credentials=credentials)
    service = client.get_service(name=full_service_name)
    
    service.template.annotations['autoscaling.knative.dev/minScale'] = str(min_instances)
    service.template.annotations['autoscaling.knative.dev/maxScale'] = str(max_instances)
    
    operation = client.update_service(request=run_v2.UpdateServiceRequest(service=service))
    return f"Scaling initiated. Operation: {operation.operation.name}"


def get_cloud_run_service_details(cred_dict: dict, project_id: str, location: str, service_name: str) -> dict:
    """
    Retrieves the deployed URL and Cloud Run Console URL for a given microservice.
    """
    clean_name = service_name.split("/")[-1]
    default_console = f"https://console.cloud.google.com/run/detail/{location}/{clean_name}/metrics?project={project_id}"
    try:
        credentials = get_gcp_credentials(cred_dict)
        client = run_v2.ServicesClient(credentials=credentials)
        full_name = f"projects/{project_id}/locations/{location}/services/{clean_name}"
        service = client.get_service(name=full_name)
        deployed_url = service.uri or ""
        return {
            "deployed_url": deployed_url,
            "console_url": default_console,
            "location": location,
            "service_name": clean_name,
            "project_id": project_id
        }
    except Exception as e:
        print(f"Error fetching Cloud Run service details for {clean_name}: {e}")
        return {
            "deployed_url": "",
            "console_url": default_console,
            "location": location,
            "service_name": clean_name,
            "project_id": project_id
        }


