from google.cloud import logging as gcp_logging
from .auth import get_gcp_credentials
import asyncio
import json
from datetime import datetime, timezone
from ventomeloganalyzer.vantom_analyzer import LogAnalyzer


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


def _run_analyzer(analyzer: LogAnalyzer, logs_text: str) -> list[dict]:
    """Synchronous wrapper — runs in a thread so it doesn't block the stream."""
    try:
        return analyzer.process_logs(logs_text)
    except Exception as e:
        print(f"[Analyzer Error] {e}")
        return []


async def stream_logs_generator(cred_dict: dict, project_id: str, service_name: str, only_errors: bool, email: str = ""):
    """
    SSE stream on one connection. Sends three event types:
      event: log          → every log entry (never blocked)
      event: notification → Gemini analysis results (runs in background)
      event: heartbeat    → keep-alive
    
    Flow:
      1. Fetch logs from GCP
      2. Yield each log immediately as event: log
      3. If any errors found, kick off Gemini analyzer in background thread
      4. On next cycle, check if analyzer finished → yield results as event: notification
      5. Logs and notifications are INDEPENDENT — logs never wait for analysis
    """
    credentials = get_gcp_credentials(cred_dict)
    client = gcp_logging.Client(project=project_id, credentials=credentials)
    
    base_filter = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service_name}"'
    if only_errors:
        base_filter += ' AND severity>=ERROR'
        
    last_timestamp = None
    
    # One analyzer instance per stream — maintains conversation memory with Gemini
    # Credentials/project/service are baked in so Gemini never sees them
    analyzer = LogAnalyzer(cred_dict, project_id, service_name, email=email)
    pending_tasks: list[asyncio.Task] = []
    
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
            
            error_logs_text = []
            
            for entry in entries:
                payload = entry.payload
                if payload is None:
                    payload = getattr(entry, 'text_payload', None) or getattr(entry, 'json_payload', None) or f"System Log: {entry.insert_id}"

                log_data = {
                    "time": entry.timestamp.isoformat() if entry.timestamp else None,
                    "severity": entry.severity,
                    "payload": payload
                }

                # Always send the log immediately
                yield _sse("log", log_data)

                # Collect error logs for analysis
                if entry.severity in ("ERROR", "CRITICAL", "ALERT", "EMERGENCY"):
                    error_logs_text.append(f"[{log_data['time']}] [{entry.severity}]\n{payload}")

            last_timestamp = entries[-1].timestamp.isoformat()

            # If there were errors, send them to Gemini in background
            if error_logs_text:
                batch_text = "\n".join(error_logs_text)
                task = asyncio.create_task(
                    asyncio.to_thread(_run_analyzer, analyzer, batch_text)
                )
                pending_tasks.append(task)

        # Check if any background analysis tasks finished → yield notifications
        still_pending = []
        for task in pending_tasks:
            if task.done():
                notifications = task.result()
                for notif in notifications:
                    yield _sse("notification", notif)
            else:
                still_pending.append(task)
        pending_tasks = still_pending

        await asyncio.sleep(1.0)
