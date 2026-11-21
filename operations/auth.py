from google.oauth2 import service_account

DEFAULT_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

def get_gcp_credentials(cred_dict: dict, scopes=None):
    if scopes is None:
        scopes = DEFAULT_SCOPES
    return service_account.Credentials.from_service_account_info(cred_dict, scopes=scopes)
