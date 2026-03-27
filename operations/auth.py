from google.oauth2 import service_account

def get_gcp_credentials(cred_dict: dict):
    return service_account.Credentials.from_service_account_info(cred_dict)