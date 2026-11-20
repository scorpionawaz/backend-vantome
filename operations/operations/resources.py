from google.cloud import run_v2
from .auth import get_gcp_credentials

def get_container_resources(cred_dict: dict, project_id: str, service_name: str, location: str = "asia-south1"):
    """Fetches the current CPU and Memory limits allocated to the container."""
    credentials = get_gcp_credentials(cred_dict)
    client = run_v2.ServicesClient(credentials=credentials)
    
    full_service_name = f"projects/{project_id}/locations/{location}/services/{service_name}"
    service = client.get_service(name=full_service_name)
    
    # Extract the hardware limits from the first container
    limits = service.template.containers[0].resources.limits
    
    return {
        "cpu_allocated": limits.get("cpu", "Not set"),
        "memory_allocated": limits.get("memory", "Not set")
    }

def update_container_resources(cred_dict: dict, project_id: str, service_name: str, cpu_limit: str, memory_limit: str, location: str = "asia-south1"):
    """
    Updates the hardware limits and triggers a new deployment.
    cpu_limit: "1", "2", "4", etc.
    memory_limit: "512Mi", "1Gi", "2Gi", etc.
    """
    credentials = get_gcp_credentials(cred_dict)
    client = run_v2.ServicesClient(credentials=credentials)
    
    full_service_name = f"projects/{project_id}/locations/{location}/services/{service_name}"
    
    # 1. Fetch the current configuration
    service = client.get_service(name=full_service_name)
    
    # 2. BULLETPROOF FIX: Replace the entire ResourceRequirements object
    service.template.containers[0].resources = run_v2.ResourceRequirements(
        limits={
            "cpu": str(cpu_limit),
            "memory": str(memory_limit)
        }
    )
    
    # 3. Push the update (This triggers a new revision deployment)
    operation = client.update_service(request=run_v2.UpdateServiceRequest(service=service))
    
    return f"Hardware update initiated. Upgrading to {cpu_limit} CPU and {memory_limit} RAM. Operation: {operation.operation.name}"

# calling example 

# print(update_container_resources(cred_dict={
#   "type": "service_account",
#   "project_id": "internship-486710",
#   "client_x509_cert_url": "https://www.googleapis.com/robot/v1/metadata/x509/prathamesh%40internship-486710.iam.gserviceaccount.com",
#   "universe_domain": "googleapis.com"
# },
# project_id="internship-486710",
# service_name="betavolt",
# location="asia-south1",
# cpu_limit=1,
# memory_limit="512Mi" or "2Gi"
# ))