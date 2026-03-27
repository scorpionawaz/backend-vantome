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

