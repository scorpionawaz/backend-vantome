import time
from datetime import datetime, timezone
from google.oauth2 import service_account
from google.cloud import logging

def stream_cloud_run_logs(project_id, service_name, key_path="credentials.json", poll_interval=2):
    try:
        # 1. Authenticate and Initialize Client
        credentials = service_account.Credentials.from_service_account_file(key_path)
        client = logging.Client(project=project_id, credentials=credentials)

        # 2. Set the baseline timestamp (so we don't pull old logs)
        # We start looking for logs created from *right now* onwards
        last_seen_timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        
        print(f"📡 Live streaming started for '{service_name}'... (Press Ctrl+C to stop)")

        # 3. The Continuous Stream Loop
        while True:
            # Filter for the specific app AND only logs newer than our last check
            filter_str = (
                f'resource.type="cloud_run_revision" '
                f'AND resource.labels.service_name="{service_name}" '
                f'AND timestamp > "{last_seen_timestamp}"'
            )

            # Fetch new logs. ASCENDING order is crucial so they flow chronologically
            iterator = client.list_entries(filter_=filter_str, order_by=logging.ASCENDING)

            for entry in iterator:
                # Update the tracker to the exact microsecond of the last seen log
                last_seen_timestamp = entry.timestamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

                # Format and print the output
                log_time = entry.timestamp.strftime("%H:%M:%S")
                payload = entry.payload if entry.payload else "No payload"
                
                print(f"[{log_time}] {entry.severity}: {payload}")

            # Pause briefly to prevent hammering the API limit
            time.sleep(poll_interval)

    except KeyboardInterrupt:
        print("\n🛑 Stream stopped by user.")
    except Exception as e:
        print(f"\n❌ Stream Error: {e}")

# --- Execute the function ---
if __name__ == "__main__":
    # Replace these with your actual details
    GCP_PROJECT = "internship-486710" 
    CLOUD_RUN_APP = "betavolt"
    
    stream_cloud_run_logs(GCP_PROJECT, CLOUD_RUN_APP)