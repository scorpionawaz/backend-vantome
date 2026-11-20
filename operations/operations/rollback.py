from google.cloud import run_v2
from .auth import get_gcp_credentials # Assuming this is where your creds logic lives

def rollback_to_previous_revision(cred_dict: dict, project_id: str, service_name: str, location: str = "asia-south1"):
    """
    Finds the second-to-last deployed revision and instantly routes 100% of traffic to it.
    """
    credentials = get_gcp_credentials(cred_dict)
    
    # We need two clients: one to list revisions, one to update the service traffic
    revision_client = run_v2.RevisionsClient(credentials=credentials)
    service_client = run_v2.ServicesClient(credentials=credentials)
    
    parent_service = f"projects/{project_id}/locations/{location}/services/{service_name}"
    
    # 1. Fetch all revisions for this service
    request = run_v2.ListRevisionsRequest(parent=parent_service)
    page_result = revision_client.list_revisions(request=request)
    
    # Convert to list and sort by creation time (newest first)
    revisions = list(page_result)
    revisions.sort(key=lambda r: r.create_time, reverse=True)
    
    if len(revisions) < 2:
        return "Error: Not enough revisions exist to perform a rollback. You need at least 2 deployments."
        
    # 2. Extract the exact ID of the previous (stable) revision
    # Example raw name: projects/../locations/../services/betavolt/revisions/betavolt-00005-abc
    previous_revision_name = revisions[1].name 
    previous_revision_id = previous_revision_name.split('/')[-1]
    
    # 3. Get the current service configuration
    service = service_client.get_service(name=parent_service)
    
    # 4. Build the new traffic routing rule (100% to the previous revision)
    traffic_target = run_v2.TrafficTarget(
        type_=run_v2.TrafficTargetAllocationType.TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION,
        revision=previous_revision_id,
        percent=100
    )
    
    # Clear old traffic rules and apply the new one
    service.traffic = [traffic_target]
    
    # 5. Push the update
    operation = service_client.update_service(request=run_v2.UpdateServiceRequest(service=service))
    
    return f"Rollback initiated! Shifting 100% of traffic back to stable revision: '{previous_revision_id}'. Operation: {operation.operation.name}"


# print(rollback_to_previous_revision(cred_dict={
#   "type": "service_account",
#   "project_id": "internship-486710",

#   "client_x509_cert_url": "https://www.googleapis.com/robot/v1/metadata/x509/prathamesh%40internship-486710.iam.gserviceaccount.com",
#   "universe_domain": "googleapis.com"
# },
# project_id="internship-486710",
# service_name="name",
# location="asia-south1"
# ))