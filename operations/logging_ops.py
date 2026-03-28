from google.cloud import logging as gcp_logging
from .auth import get_gcp_credentials
import asyncio
import json
from datetime import datetime, timezone


def fetch_logs(cred_dict: dict, project_id: str, service_name: str, only_errors: bool, limit: int):
    credentials = get_gcp_credentials(cred_dict)
    client = gcp_logging.Client(project=project_id, credentials=credentials)
    
    filter_str = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service_name}"'
    if only_errors:
        filter_str += ' AND severity>=ERROR'
        
    iterator = client.list_entries(filter_=filter_str, order_by=gcp_logging.DESCENDING, max_results=limit)
    
    results = []
    for entry in iterator:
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


def _sse(event_type: str, data: dict) -> str:
    """Format a named SSE event."""
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


async def stream_logs_generator(cred_dict: dict, project_id: str, service_name: str, only_errors: bool):
    """
    SSE stream that yields two event types on one connection:
      event: log          → every log entry as it arrives
      event: notification → immediately after any entry that is an error
    """
    credentials = get_gcp_credentials(cred_dict)
    client = gcp_logging.Client(project=project_id, credentials=credentials)
    
    base_filter = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service_name}"'
    if only_errors:
        base_filter += ' AND severity>=ERROR'
        
    last_timestamp = None
    
    while True:
        current_filter = base_filter
        if last_timestamp:
            current_filter += f' AND timestamp>"{last_timestamp}"'
            
        max_results = 50 if last_timestamp is None else 100
        
        entries = await asyncio.to_thread(
            _fetch_log_entries_sync, client, current_filter, max_results
        )

        if entries:
            entries.reverse()  # oldest first
            
            for entry in entries:
                payload = entry.payload
                if payload is None:
                    payload = getattr(entry, 'text_payload', None) or getattr(entry, 'json_payload', None) or f"System Log: {entry.insert_id}"

                log_data = {
                    "time": entry.timestamp.isoformat() if entry.timestamp else None,
                    "severity": entry.severity,
                    "payload": payload
                }

                # Always send the log
                yield _sse("log", log_data)

                # If this single entry is an error → send a notification right after it
                if entry.severity in ("ERROR", "CRITICAL", "ALERT", "EMERGENCY"):
                    yield _sse("notification", {
                        "level": "critical" if entry.severity in ("CRITICAL", "ALERT", "EMERGENCY") else "error",
                        "title": f"{entry.severity} detected",
                        "message": str(payload)[:300],
                        "time": log_data["time"],
                    })

            last_timestamp = entries[-1].timestamp.isoformat()

        await asyncio.sleep(1.0)
