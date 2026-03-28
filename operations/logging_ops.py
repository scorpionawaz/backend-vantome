from google.cloud import logging as gcp_logging
from .auth import get_gcp_credentials
import asyncio
import json

def fetch_logs(cred_dict: dict, project_id: str, service_name: str, only_errors: bool, limit: int):
    credentials = get_gcp_credentials(cred_dict)
    client = gcp_logging.Client(project=project_id, credentials=credentials)
    
    filter_str = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service_name}"'
    if only_errors:
        filter_str += ' AND severity>=ERROR'
        
    iterator = client.list_entries(filter_=filter_str, order_by=gcp_logging.DESCENDING, max_results=limit)
    
    results = []
    for entry in iterator:
        # Fallback for payload in case entry.payload is None (which can happen with certain log types)
        payload = entry.payload
        if payload is None:
            payload = getattr(entry, 'text_payload', None) or getattr(entry, 'json_payload', None)
            if payload is None:
                payload = f"System Log (no payload): insert_id={entry.insert_id}"
                
        results.append({
            "time": entry.timestamp.isoformat() if entry.timestamp else None,
            "severity": entry.severity,
            "payload": payload
        })
    return results

def _fetch_log_entries_sync(client, current_filter: str, max_results: int):
    """Synchronous helper to call the blocking GCP logging SDK in a thread."""
    iterator = client.list_entries(
        filter_=current_filter,
        order_by=gcp_logging.DESCENDING,
        max_results=max_results
    )
    return list(iterator)


async def stream_logs_generator(cred_dict: dict, project_id: str, service_name: str, only_errors: bool):
    """
    Async generator to yield logs. Used for Server-Sent Events (SSE) streaming to the frontend.
    We poll Google Cloud Logging every few seconds for new logs.
    The blocking GCP SDK calls are offloaded to a thread pool so the event loop stays free.
    """
    credentials = get_gcp_credentials(cred_dict)
    client = gcp_logging.Client(project=project_id, credentials=credentials)
    
    base_filter_str = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service_name}"'
    if only_errors:
        base_filter_str += ' AND severity>=ERROR'
        
    last_timestamp = None
    
    while True:
        current_filter = base_filter_str
        if last_timestamp:
            current_filter += f' AND timestamp>"{last_timestamp}"'
            
        # For the first request, fetch max 50 logs. Afterwards, fetch any new ones.
        max_results = 50 if last_timestamp is None else 100
        
        # Run blocking GCP SDK call in a thread pool to avoid starving the event loop
        entries = await asyncio.to_thread(
            _fetch_log_entries_sync, client, current_filter, max_results
        )

        if entries:
            # We fetched DESCENDING (newest first). 
            # We yield them in ASCENDING order (oldest to newest) to stream correctly.
            entries.reverse()
            
            for entry in entries:
                payload = entry.payload
                if payload is None:
                    payload = getattr(entry, 'text_payload', None) or getattr(entry, 'json_payload', None) or f"System Log: {entry.insert_id}"
                    
                log_data = {
                    "time": entry.timestamp.isoformat() if entry.timestamp else None,
                    "severity": entry.severity,
                    "payload": payload
                }
                
                # Format required by Server-Sent Events (SSE)
                yield f"data: {json.dumps(log_data)}\n\n"
                
            last_timestamp = entries[-1].timestamp.isoformat()
            
        # Poll every 3 seconds for new logs
        await asyncio.sleep(1.0)
