from datetime import datetime, timezone
from . import metrics, logging_ops

def get_agent_observation_state(cred_dict: dict, project_id: str, service_name: str, window_seconds: int = 60):
    now = datetime.now(timezone.utc)
    
    # 1. Fetch ALL the "God Mode" metrics
    current_metrics = metrics.get_god_mode_metrics(cred_dict, project_id, service_name, minutes_ago=1)

    # 2. Fetch the recent logs (all severities: INFO, WARNING, ERROR, limit=5)
    recent_logs = logging_ops.fetch_logs(cred_dict, project_id, service_name, only_errors=False, limit=5)
    latest_log = recent_logs[0] if recent_logs else None

    # 3. Fetch recent error logs specifically
    raw_logs = logging_ops.fetch_logs(cred_dict, project_id, service_name, only_errors=True, limit=5)

    # 4. Detect active crash/error in recent logs or raw error logs
    active_error = None
    error_keywords = [
        "crash", "traceback", "zerodivisionerror", "exception", "500 internal",
        "memory limit", "memory spike", "memory leak", "oom", "killed", "kill",
        "fatal", "panic", "segmentation fault", "timeout exceeded", "error"
    ]

    for log in recent_logs:
        sev = str(log.get("severity") or "").upper()
        p = str(log.get("payload") or "").lower()
        if "system log (no payload)" in p:
            continue
        if any(s in sev for s in ["ERROR", "CRITICAL", "EMERGENCY", "FATAL", "ALERT"]) or any(k in p for k in error_keywords):
            active_error = log
            break

    if not active_error and raw_logs:
        for log in raw_logs:
            p = str(log.get("payload") or "").lower()
            if "system log (no payload)" in p:
                continue
            active_error = log
            break
    
    # 5. MIX IT ALL: The Ultimate State Vector
    snapshot = {
        "timestamp": now.isoformat(),
        "service": service_name,
        "project": project_id,
        "latest_log": latest_log,
        "active_error": active_error,
        "recent_logs": recent_logs,
        "state": {
            "traffic": {
                "success_2xx": current_metrics.get("requests_2xx", 0),
                "client_errors_4xx": current_metrics.get("requests_4xx", 0),
                "server_errors_5xx": current_metrics.get("requests_5xx", 0),
                "overall_latency_ms": current_metrics.get("overall_latency_ms", 0),
                "startup_latency_ms": current_metrics.get("startup_latency_ms", 0),
                "concurrent_requests": current_metrics.get("concurrent_requests", 0)
            },
            "infrastructure": {
                "cpu_percent": current_metrics.get("cpu_percent", 0),
                "memory_percent": current_metrics.get("memory_percent", 0),
                "active_containers": current_metrics.get("active_instances", 0),
                "idle_containers": current_metrics.get("idle_instances", 0),
                "billable_time_seconds": current_metrics.get("billable_time_seconds", 0)
            },
            "network": {
                "sent_bytes": current_metrics.get("network_sent_bytes", 0),
                "received_bytes": current_metrics.get("network_received_bytes", 0)
            },
            "latest_log": latest_log,
            "active_error": active_error,
            "recent_error_logs": [log["payload"] for log in raw_logs],
            "raw_errors": raw_logs
        }
    }
    
    return snapshot
