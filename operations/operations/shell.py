import subprocess
import tempfile
import json
import os

def execute_gcp_command(cred_dict: dict, command: str):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as temp_key:
        json.dump(cred_dict, temp_key)
        temp_key_path = temp_key.name

    try:
        auth_cmd = f"gcloud auth activate-service-account --key-file={temp_key_path}"
        subprocess.run(auth_cmd, shell=True, check=True, capture_output=True)

        if not command.strip().startswith("gcloud "):
            return {"error": "Only gcloud commands are permitted."}
            
        result = subprocess.run(command, shell=True, capture_output=True, text=True)
        return {"status": "success", "output": result.stdout} if result.returncode == 0 else {"status": "error", "output": result.stderr}
    finally:
        if os.path.exists(temp_key_path):
            os.remove(temp_key_path)