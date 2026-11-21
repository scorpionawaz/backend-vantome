from google.cloud import run_v2
from .auth import get_gcp_credentials

def list_service_revisions(cred_dict: dict, project_id: str, service_name: str, location: str = "asia-south1", limit: int = 5):
    """
    Lists recent Cloud Run revisions for the given service, including their traffic allocation.
    """
    credentials = get_gcp_credentials(cred_dict)
    revision_client = run_v2.RevisionsClient(credentials=credentials)
    service_client = run_v2.ServicesClient(credentials=credentials)
    
    parent_service = f"projects/{project_id}/locations/{location}/services/{service_name}"
    
    # Get current service to see active traffic percentages
    traffic_map = {}
    try:
        service = service_client.get_service(name=parent_service)
        for t in service.traffic:
            traffic_map[t.revision] = t.percent
    except Exception as e:
        print(f"Warning: unable to fetch service traffic mapping: {e}")
        
    request = run_v2.ListRevisionsRequest(parent=parent_service)
    page_result = revision_client.list_revisions(request=request)
    
    revisions = list(page_result)
    revisions.sort(key=lambda r: r.create_time, reverse=True)
    
    result = []
    for idx, r in enumerate(revisions[:limit]):
        rev_id = r.name.split('/')[-1]
        result.append({
            "revision_id": rev_id,
            "created": str(r.create_time),
            "traffic_percent": traffic_map.get(rev_id, 0),
            "is_latest": (idx == 0)
        })
    return result


def roll_forward_to_latest_revision(cred_dict: dict, project_id: str, service_name: str, location: str = "asia-south1"):
    """
    Finds the latest (newest) deployed revision and instantly routes 100% of traffic to it.
    Use this to roll forward to the newest revision, undo a rollback, or activate recently deployed code.
    """
    credentials = get_gcp_credentials(cred_dict)
    revision_client = run_v2.RevisionsClient(credentials=credentials)
    service_client = run_v2.ServicesClient(credentials=credentials)
    
    parent_service = f"projects/{project_id}/locations/{location}/services/{service_name}"
    
    # 1. Fetch all revisions for this service
    request = run_v2.ListRevisionsRequest(parent=parent_service)
    page_result = revision_client.list_revisions(request=request)
    
    revisions = list(page_result)
    revisions.sort(key=lambda r: r.create_time, reverse=True)
    
    if not revisions:
        return "Error: No revisions found for this service."
        
    # 2. Extract the newest revision ID (revisions[0])
    latest_revision_name = revisions[0].name
    latest_revision_id = latest_revision_name.split('/')[-1]
    
    # 3. Get the current service configuration
    service = service_client.get_service(name=parent_service)
    
    # 4. Route 100% of traffic to the latest revision
    traffic_target = run_v2.TrafficTarget(
        type_=run_v2.TrafficTargetAllocationType.TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION,
        revision=latest_revision_id,
        percent=100
    )
    service.traffic = [traffic_target]
    
    # 5. Push the update
    operation = service_client.update_service(request=run_v2.UpdateServiceRequest(service=service))
    
    return f"Roll-forward complete! Shifted 100% of traffic to the latest revision: '{latest_revision_id}'. Operation: {operation.operation.name}"


def route_traffic_to_revision(cred_dict: dict, project_id: str, service_name: str, revision_id: str, percent: int = 100, location: str = "asia-south1"):
    """
    Routes a specified percentage of traffic to a specific revision.
    """
    credentials = get_gcp_credentials(cred_dict)
    service_client = run_v2.ServicesClient(credentials=credentials)
    
    parent_service = f"projects/{project_id}/locations/{location}/services/{service_name}"
    service = service_client.get_service(name=parent_service)
    
    traffic_target = run_v2.TrafficTarget(
        type_=run_v2.TrafficTargetAllocationType.TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION,
        revision=revision_id,
        percent=percent
    )
    service.traffic = [traffic_target]
    
    operation = service_client.update_service(request=run_v2.UpdateServiceRequest(service=service))
    return f"Traffic updated! Shifted {percent}% of traffic to revision: '{revision_id}'. Operation: {operation.operation.name}"
