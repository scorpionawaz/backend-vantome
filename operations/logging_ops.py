from google.cloud import logging as gcp_logging
from .auth import get_gcp_credentials

def fetch_logs(cred_dict: dict, project_id: str, service_name: str, only_errors: bool, limit: int):
    credentials = get_gcp_credentials(cred_dict)
    client = gcp_logging.Client(project=project_id, credentials=credentials)
    
    filter_str = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service_name}"'
    if only_errors:
        filter_str += ' AND severity>=ERROR'
        
    iterator = client.list_entries(filter_=filter_str, order_by=gcp_logging.DESCENDING, max_results=limit)
    return [{"time": entry.timestamp.isoformat(), "severity": entry.severity, "payload": entry.payload} for entry in iterator]
