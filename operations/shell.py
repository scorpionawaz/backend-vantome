import subprocess
import tempfile
import json
import os
import shutil

def execute_gcp_command(cred_dict: dict, command: str):
    if not shutil.which("gcloud"):
        return {
            "status": "error",
            "error": "The 'gcloud' CLI is not installed in this environment. Please use the dedicated native tools instead (e.g., 'list_revisions', 'roll_forward_to_latest_revision', 'rollback_service', 'update_container_resources')."
        }

    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as temp_key:
        json.dump(cred_dict, temp_key)
        temp_key_path = temp_key.name

    try:
        auth_cmd = f"gcloud auth activate-service-account --key-file={temp_key_path}"
        auth_res = subprocess.run(auth_cmd, shell=True, capture_output=True, text=True)
        if auth_res.returncode != 0:
            return {
                "status": "error",
                "error": f"gcloud auth failed: {auth_res.stderr or auth_res.stdout}"
            }

        cmd_clean = command.strip()
        if not cmd_clean.startswith("gcloud "):
            return {"status": "error", "error": "Only gcloud commands are permitted."}

        # Auto-append project if missing and available
        project_id = cred_dict.get("project_id")
        if project_id and "--project" not in cmd_clean:
            cmd_clean = f"{cmd_clean} --project={project_id}"

        result = subprocess.run(cmd_clean, shell=True, capture_output=True, text=True)
        return {"status": "success", "output": result.stdout} if result.returncode == 0 else {"status": "error", "output": result.stderr}
    except Exception as e:
        return {"status": "error", "error": f"Failed to execute gcloud command: {str(e)}"}
    finally:
        if os.path.exists(temp_key_path):
            try:
                os.remove(temp_key_path)
            except OSError:
                pass
