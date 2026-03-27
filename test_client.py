import requests
import json
import sys

# Base URL for the FastAPI backend running locally
BASE_URL = "http://localhost:8000"
CREDENTIALS_FILE = "credentials.json"
LOCATION = "us-central1" # Change if your Cloud Run services are elsewhere

def main():
    print("Starting API Integration Test Client...\n")

    # 1. Load GCP Credentials from file
    print(f"[1] Loading '{CREDENTIALS_FILE}'...")
    try:
        with open(CREDENTIALS_FILE, "r") as f:
            credentials_data = json.load(f)
    except FileNotFoundError:
        print(f"Error: Could not find '{CREDENTIALS_FILE}'. Make sure it exists in the same directory.")
        sys.exit(1)
    except json.JSONDecodeError:
        print(f"Error: '{CREDENTIALS_FILE}' is not a valid JSON file.")
        sys.exit(1)
    
    # 2. Register the Agent with Credentials
    print("\n[2] Registering an Agent to pass Cloud Run Credentials...")
    payload = {
        "microserviceName": "Test Client Service",
        "agentName": "TestGCPClientAgent",
        "operationMode": "testing",
        "rawFileContent": credentials_data
    }
    
    response = requests.post(f"{BASE_URL}/api/services", json=payload)
    if response.status_code != 201:
        print(f"Failed to register agent. Status: {response.status_code}\nResponse: {response.text}")
        sys.exit(1)
        
    agent_info = response.json()
    agent_id = agent_info["data"]["agentId"]
    print(f"Agent registered successfully! Agent ID: {agent_id}")

    # 3. List accessible GCP Projects
    print(f"\n[3] Fetching accessible GCP projects for Agent ID: {agent_id}...")
    proj_response = requests.get(f"{BASE_URL}/api/gcp/{agent_id}/projects")
    if proj_response.status_code != 200:
        print(f"Failed to fetch projects. Status: {proj_response.status_code}\nResponse: {proj_response.text}")
        sys.exit(1)
        
    projects_data = proj_response.json()
    projects_list = projects_data.get("data", [])
    
    if not projects_list:
        print("No active GCP projects found that this Service Account has access to.")
        sys.exit(0)

    print(f"Found {len(projects_list)} active project(s):")
    for i, p in enumerate(projects_list):
        print(f"   {i + 1}. {p['display_name']} (ID: {p['project_id']})")

    # Select the first project automatically format
    selected_project_id = projects_list[0]["project_id"]
    print(f"\n--> Automatically selecting the first project: '{selected_project_id}'")

    # 4. List Cloud Run Services for that project
    print(f"\n[4] Fetching Cloud Run services for project '{selected_project_id}' in region '{LOCATION}'...")
    params = {
        "project_id": selected_project_id,
        "location": LOCATION
    }
    services_response = requests.get(f"{BASE_URL}/api/gcp/{agent_id}/services", params=params)
    
    if services_response.status_code != 200:
        print(f"Failed to fetch Cloud Run services. Status: {services_response.status_code}\nResponse: {services_response.text}")
        sys.exit(1)
        
    services_data = services_response.json()
    cloud_run_services = services_data.get("data", [])

    if not cloud_run_services:
        print("No Cloud Run services found in this project and location.")
    else:
        print(f"Found {len(cloud_run_services)} Cloud Run service(s):")
        for srv in cloud_run_services:
            print(f"\n   - Name: {srv['name']}")
            print(f"     URI : {srv.get('uri', 'N/A')}")
            
    print("\nTest completed successfully!")

if __name__ == "__main__":
    main()
