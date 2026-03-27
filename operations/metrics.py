from google.cloud import monitoring_v3
from google.protobuf.timestamp_pb2 import Timestamp
from datetime import datetime, timedelta, timezone
from .auth import get_gcp_credentials

def get_god_mode_metrics(cred_dict: dict, project_id: str, service_name: str, minutes_ago: int = 5):
    credentials = get_gcp_credentials(cred_dict)
    client = monitoring_v3.MetricServiceClient(credentials=credentials)
    project_name = f"projects/{project_id}"

    now = datetime.now(timezone.utc)
    start_time = now - timedelta(minutes=minutes_ago)
    
    interval = monitoring_v3.TimeInterval({
        "end_time": Timestamp(seconds=int(now.timestamp())),
        "start_time": Timestamp(seconds=int(start_time.timestamp())),
    })

    # Helper function to fetch standard metrics
    # Helper function to fetch standard metrics
    def fetch_metric(metric_type, extra_filter=""):
        filter_str = f'metric.type = "{metric_type}" AND resource.labels.service_name = "{service_name}" {extra_filter}'
        results = client.list_time_series(request={"name": project_name, "filter": filter_str, "interval": interval})
        
        # Grab the most recent data point
        for series in results:
            for point in series.points:
                # Add ._pb to access the raw protocol buffer methods
                if point.value._pb.HasField("double_value"): 
                    return round(point.value.double_value, 2)
                if point.value._pb.HasField("int64_value"): 
                    return point.value.int64_value
                if point.value._pb.HasField("distribution_value"): 
                    return round(point.value.distribution_value.mean, 2)
        return 0.0

    # Fetching the metrics from your screenshot
    data = {
        # --- Infrastructure Health ---
        "cpu_percent": fetch_metric("run.googleapis.com/container/cpu/utilizations") * 100,
        "memory_percent": fetch_metric("run.googleapis.com/container/memory/utilizations") * 100,
        "active_instances": fetch_metric("run.googleapis.com/container/instance_count", 'AND metric.labels.state = "active"'),
        "idle_instances": fetch_metric("run.googleapis.com/container/instance_count", 'AND metric.labels.state = "idle"'),
        "billable_time_seconds": fetch_metric("run.googleapis.com/container/billable_instance_time"),
        
        # --- Traffic & User Experience ---
        "overall_latency_ms": fetch_metric("run.googleapis.com/request_latencies"),
        "startup_latency_ms": fetch_metric("run.googleapis.com/container/startup_latencies"),
        "requests_2xx": fetch_metric("run.googleapis.com/request_count", 'AND metric.labels.response_code_class = "2xx"'),
        "requests_4xx": fetch_metric("run.googleapis.com/request_count", 'AND metric.labels.response_code_class = "4xx"'),
        "requests_5xx": fetch_metric("run.googleapis.com/request_count", 'AND metric.labels.response_code_class = "5xx"'),
        
        # --- Network & Load ---
        "concurrent_requests": fetch_metric("run.googleapis.com/container/max_request_concurrencies"),
        "network_sent_bytes": fetch_metric("run.googleapis.com/container/network/sent_bytes_count"),
        "network_received_bytes": fetch_metric("run.googleapis.com/container/network/received_bytes_count")
    }
    
    return data
    