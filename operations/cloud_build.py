import logging
from typing import Dict, Any, Optional
from google.auth.transport.requests import AuthorizedSession
from .auth import get_gcp_credentials

logger = logging.getLogger(__name__)

def get_service_github_repo(
    cred_dict: dict,
    project_id: str,
    service_name: str,
    location: str = "global"
) -> Optional[Dict[str, Any]]:
    """
    Discovers the GitHub repository linked to a Cloud Run service via Cloud Build triggers.
    
    Resolution flow:
    1. Checks 'global' triggers first (where 1st-gen GitHub App triggers reside).
    2. Falls back to regional locations if necessary.
    3. Matches triggers based on service substitutions, tags, description, or trigger name.
    4. Extracts owner, repo, branch pattern, and full https://github.com URL.
    """
    try:
        credentials = get_gcp_credentials(cred_dict)
        session = AuthorizedSession(credentials)
        
        locations_to_check = [location]
        if location != "global":
            locations_to_check.insert(0, "global")
        # Also check common service regions if not already in list
        for fallback_loc in ["asia-south1", "us-central1"]:
            if fallback_loc not in locations_to_check:
                locations_to_check.append(fallback_loc)

        for loc in locations_to_check:
            url = f"https://cloudbuild.googleapis.com/v1/projects/{project_id}/locations/{loc}/triggers"
            resp = session.get(url, timeout=10)
            if resp.status_code != 200:
                continue

            triggers = resp.json().get("triggers", [])
            for t in triggers:
                subs = t.get("substitutions") or {}
                build_subs = (t.get("build") or {}).get("substitutions") or {}
                tags = t.get("tags") or []
                name = t.get("name") or ""
                desc = t.get("description") or ""

                is_match = (
                    subs.get("_SERVICE_NAME") == service_name or
                    build_subs.get("_SERVICE_NAME") == service_name or
                    service_name in tags or
                    service_name in name or
                    service_name in desc
                )

                if is_match or len(triggers) == 1:
                    # 1st-gen GitHub App trigger
                    gh = t.get("github")
                    if gh and gh.get("owner") and gh.get("name"):
                        owner = gh["owner"]
                        repo = gh["name"]
                        raw_branch = (gh.get("push") or {}).get("branch", "main")
                        branch = raw_branch.strip("^$") if raw_branch else "main"
                        
                        return {
                            "repo_url": f"https://github.com/{owner}/{repo}",
                            "owner": owner,
                            "repo": repo,
                            "branch": branch,
                            "trigger_id": t.get("id"),
                            "trigger_name": name,
                            "trigger_location": loc,
                            "trigger_type": "github_app_1st_gen"
                        }

                    # 2nd-gen repository event config
                    repo_config = t.get("repositoryEventConfig")
                    if repo_config:
                        repo_path = repo_config.get("repository", "")
                        raw_branch = (repo_config.get("push") or {}).get("branch", "main")
                        branch = raw_branch.strip("^$") if raw_branch else "main"
                        # Example path: projects/.../locations/.../connections/.../repositories/owner-repo
                        repo_name = repo_path.split("/")[-1] if "/" in repo_path else repo_path
                        return {
                            "repo_url": f"https://github.com/{repo_name.replace('-', '/')}",
                            "owner": repo_name.split("-")[0] if "-" in repo_name else "",
                            "repo": "-".join(repo_name.split("-")[1:]) if "-" in repo_name else repo_name,
                            "branch": branch,
                            "trigger_id": t.get("id"),
                            "trigger_name": name,
                            "trigger_location": loc,
                            "trigger_type": "repository_event_2nd_gen"
                        }

    except Exception as e:
        logger.warning(f"Failed to fetch Cloud Build trigger for {service_name}: {e}")

    return None
