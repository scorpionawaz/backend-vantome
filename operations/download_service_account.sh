#!/usr/bin/env bash
# =================================================================================
# CLOUD RUN SERVICE ACCOUNT KEY DOWNLOADER & ACCESS TOOL
# =================================================================================
# 1. Finds your Google Cloud Project
# 2. Lists all Cloud Run Services in that project and lets you SELECT one
# 3. Automatically finds the Service Account attached to that Cloud Run Service
# 4. Downloads the Service Account JSON key for that specific service
# 5. Explains how to authenticate and access that Cloud Run service
# 6. Restores your original user login so your CLI is never hijacked
# =================================================================================

set -eo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
MAGENTA='\033[0;35m'
BOLD='\033[1m'
NC='\033[0m'

PROJECT_ID=""
TARGET_SERVICE=""
KEY_FILE=""

# --- Parse CLI arguments if provided ---
while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--project)
      PROJECT_ID="$2"
      shift 2
      ;;
    -s|--service)
      TARGET_SERVICE="$2"
      shift 2
      ;;
    -k|--key-file)
      KEY_FILE="$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [OPTIONS]"
      echo ""
      echo "Options:"
      echo "  -p, --project PROJECT_ID     Google Cloud Project ID (e.g. machcon, aioh-510717)"
      echo "  -s, --service SERVICE_NAME   Cloud Run Service name (e.g. machcon, aioh-core-service)"
      echo "  -k, --key-file FILENAME      Output path for the service account JSON key"
      echo "  -h, --help                   Show this help message"
      exit 0
      ;;
    *)
      if [ -z "$PROJECT_ID" ]; then
        PROJECT_ID="$1"
      elif [ -z "$TARGET_SERVICE" ]; then
        TARGET_SERVICE="$1"
      fi
      shift
      ;;
  esac
done

echo -e "${CYAN}========================================================================${NC}"
echo -e "${BOLD}${CYAN} Google Cloud Run - Service Account Downloader & Access Manager${NC}"
echo -e "${CYAN}========================================================================${NC}"

# --- 1. Check gcloud CLI ---
if ! command -v gcloud &> /dev/null; then
  echo -e "\n${RED}[ERROR] 'gcloud' CLI was not found in PATH.${NC}"
  echo "Please install Google Cloud SDK: https://cloud.google.com/sdk/docs/install"
  exit 1
fi

# --- 2. Ensure User Login (Prioritize Human User Accounts) ---
echo -e "\n${YELLOW}[1/4] Checking Google Cloud Authentication...${NC}"

# Look for human accounts first (not ending in gserviceaccount.com)
HUMAN_ACCOUNTS=$(gcloud auth list --format="value(account)" 2>/dev/null | grep -v 'gserviceaccount\.com' || true)
ACTIVE_ACCOUNT=$(gcloud auth list --filter="status:ACTIVE" --format="value(account)" 2>/dev/null | head -n 1 || true)

# If current active account is a service account, auto-switch back to human account
if [[ "$ACTIVE_ACCOUNT" == *"gserviceaccount.com"* ]] && [ -n "$HUMAN_ACCOUNTS" ]; then
  FIRST_HUMAN=$(echo "$HUMAN_ACCOUNTS" | head -n 1)
  echo -e "${YELLOW}Notice: Current session was set to service account '${ACTIVE_ACCOUNT}'.${NC}"
  echo -e "Switching back to human user: ${GREEN}${FIRST_HUMAN}${NC}..."
  gcloud config set account "${FIRST_HUMAN}" >/dev/null 2>&1
  ACTIVE_ACCOUNT="${FIRST_HUMAN}"
fi

if [ -z "${ACTIVE_ACCOUNT}" ]; then
  echo -e "${RED}[WARN] No active Google Cloud account detected.${NC}"
  read -r -p "Would you like to log in now using 'gcloud auth login'? [Y/n]: " do_login
  do_login=${do_login:-Y}
  if [[ "$do_login" =~ ^[Yy]$ ]]; then
    gcloud auth login
    ACTIVE_ACCOUNT=$(gcloud auth list --filter="status:ACTIVE" --format="value(account)" 2>/dev/null | head -n 1 || true)
  fi
fi

if [ -z "${ACTIVE_ACCOUNT}" ]; then
  echo -e "${RED}[ERROR] An authenticated gcloud session is required. Exiting.${NC}"
  exit 1
fi
echo -e "--> Logged in as: ${GREEN}${ACTIVE_ACCOUNT}${NC}"

# Ensure we restore this user account if anything happens
RESTORE_ACCOUNT="${ACTIVE_ACCOUNT}"
cleanup() {
  if [ -n "${RESTORE_ACCOUNT}" ]; then
    gcloud config set account "${RESTORE_ACCOUNT}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# --- 3. Determine Project ID ---
echo -e "\n${YELLOW}[2/4] Selecting Google Cloud Project...${NC}"
CURRENT_GCP_PROJECT=$(gcloud config get-value project 2>/dev/null || true)

if [ -z "${PROJECT_ID}" ]; then
  echo -e "Available GCP Projects:"
  echo -e "${MAGENTA}------------------------------------------------------------------------${NC}"
  PROJECT_LINES=$(gcloud projects list --format="value(projectId,name)" 2>/dev/null || true)
  
  if [ -n "$PROJECT_LINES" ]; then
    PROJ_ARRAY=()
    idx=1
    while IFS=$'\t' read -r pid pname; do
      if [ -n "$pid" ]; then
        PROJ_ARRAY+=("$pid")
        echo -e "  [${idx}] ${BOLD}${pid}${NC} (${pname:-no name})"
        idx=$((idx + 1))
      fi
    done <<< "$PROJECT_LINES"
    echo -e "${MAGENTA}------------------------------------------------------------------------${NC}"
    
    DEFAULT_PROJ_IDX=1
    # If CURRENT_GCP_PROJECT matches one, find its index
    for i in "${!PROJ_ARRAY[@]}"; do
      if [ "${PROJ_ARRAY[$i]}" == "$CURRENT_GCP_PROJECT" ]; then
        DEFAULT_PROJ_IDX=$((i + 1))
        break
      fi
    done

    read -r -p "Select project number [1-${#PROJ_ARRAY[@]}] or type project ID [default: ${DEFAULT_PROJ_IDX}]: " p_choice
    p_choice="${p_choice:-$DEFAULT_PROJ_IDX}"
    
    if [[ "$p_choice" =~ ^[0-9]+$ ]] && [ "$p_choice" -ge 1 ] && [ "$p_choice" -le "${#PROJ_ARRAY[@]}" ]; then
      PROJECT_ID="${PROJ_ARRAY[$((p_choice - 1))]}"
    else
      PROJECT_ID="$p_choice"
    fi
  else
    DEFAULT_PROJECT="${CURRENT_GCP_PROJECT:-machcon}"
    read -r -p "Enter Target Project ID [default: ${DEFAULT_PROJECT}]: " input_proj
    PROJECT_ID="${input_proj:-${DEFAULT_PROJECT}}"
  fi
fi

echo -e "--> Selected Project: ${GREEN}${PROJECT_ID}${NC}"
gcloud config set project "${PROJECT_ID}" >/dev/null 2>&1

# --- 4. Query Cloud Run Services & Let User Select ---
echo -e "\n${YELLOW}[3/4] Finding Cloud Run Services in '${PROJECT_ID}'...${NC}"

# Fetch services in JSON format to extract name, region, URL, and serviceAccount
RAW_SERVICES_JSON=$(gcloud run services list --project="${PROJECT_ID}" \
  --format="json(metadata.name,region,status.url,spec.template.spec.serviceAccountName)" 2>/dev/null || echo "[]")

SERVICE_COUNT=$(echo "${RAW_SERVICES_JSON}" | grep -c '"name"' || true)

if [ "${SERVICE_COUNT}" -eq 0 ]; then
  echo -e "${RED}[WARN] No Cloud Run services found in project '${PROJECT_ID}'.${NC}"
  read -r -p "Enter Cloud Run service name manually (or press Enter to exit): " manual_svc
  if [ -z "$manual_svc" ]; then
    echo "Exiting."
    exit 0
  fi
  TARGET_SERVICE="$manual_svc"
  SELECTED_REGION="asia-south1"
  SELECTED_URL=""
  ATTACHED_SA=""
else
  # Parse services into arrays using python or awk/sed
  echo -e "Found ${SERVICE_COUNT} Cloud Run service(s) in '${PROJECT_ID}':"
  echo -e "${MAGENTA}------------------------------------------------------------------------${NC}"
  
  # Use python helper to parse cleanly
  PARSED_LIST=$(python -c '
import json, sys
data = json.loads(sys.stdin.read())
for i, item in enumerate(data):
    name = item.get("metadata", {}).get("name", "")
    region = item.get("region", "")
    url = item.get("status", {}).get("url", "")
    sa = item.get("spec", {}).get("template", {}).get("spec", {}).get("serviceAccountName", "")
    print(f"{i+1}\t{name}\t{region}\t{url}\t{sa}")
' <<< "${RAW_SERVICES_JSON}" 2>/dev/null || true)

  SVC_NAMES=()
  SVC_REGIONS=()
  SVC_URLS=()
  SVC_SAS=()

  while IFS=$'\t' read -r idx sname sregion surl ssa; do
    if [ -n "$sname" ]; then
      SVC_NAMES+=("$sname")
      SVC_REGIONS+=("$sregion")
      SVC_URLS+=("$surl")
      SVC_SAS+=("$ssa")
      echo -e "  [${idx}] ${BOLD}${sname}${NC} | Region: ${sregion} | URL: ${CYAN}${surl}${NC}"
      if [ -n "$ssa" ]; then
        echo -e "      Attached Service Account: ${YELLOW}${ssa}${NC}"
      else
        echo -e "      Attached Service Account: ${YELLOW}(Default Compute Service Account)${NC}"
      fi
    fi
  done <<< "${PARSED_LIST}"
  echo -e "${MAGENTA}------------------------------------------------------------------------${NC}"

  if [ -z "${TARGET_SERVICE}" ]; then
    read -r -p "Select Cloud Run service [1-${#SVC_NAMES[@]}] [default: 1]: " svc_choice
    svc_choice="${svc_choice:-1}"
    
    if [[ "$svc_choice" =~ ^[0-9]+$ ]] && [ "$svc_choice" -ge 1 ] && [ "$svc_choice" -le "${#SVC_NAMES[@]}" ]; then
      CHOICE_INDEX=$((svc_choice - 1))
      TARGET_SERVICE="${SVC_NAMES[$CHOICE_INDEX]}"
      SELECTED_REGION="${SVC_REGIONS[$CHOICE_INDEX]}"
      SELECTED_URL="${SVC_URLS[$CHOICE_INDEX]}"
      ATTACHED_SA="${SVC_SAS[$CHOICE_INDEX]}"
    else
      TARGET_SERVICE="$svc_choice"
      SELECTED_REGION="asia-south1"
      SELECTED_URL=""
      ATTACHED_SA=""
    fi
  else
    # Find match for TARGET_SERVICE in parsed list
    CHOICE_INDEX=-1
    for i in "${!SVC_NAMES[@]}"; do
      if [ "${SVC_NAMES[$i]}" == "${TARGET_SERVICE}" ]; then
        CHOICE_INDEX=$i
        SELECTED_REGION="${SVC_REGIONS[$i]}"
        SELECTED_URL="${SVC_URLS[$i]}"
        ATTACHED_SA="${SVC_SAS[$i]}"
        break
      fi
    done
  fi
fi

echo -e "--> Selected Service : ${GREEN}${BOLD}${TARGET_SERVICE}${NC}"
[ -n "${SELECTED_REGION}" ] && echo -e "--> Region           : ${SELECTED_REGION}"
[ -n "${SELECTED_URL}" ] && echo -e "--> Live Service URL : ${CYAN}${SELECTED_URL}${NC}"

# --- 5. Determine the Exact Service Account for this Cloud Run Service ---
if [ -z "${ATTACHED_SA}" ]; then
  # Describe service to fetch service account directly
  ATTACHED_SA=$(gcloud run services describe "${TARGET_SERVICE}" \
    --project="${PROJECT_ID}" \
    --region="${SELECTED_REGION:-asia-south1}" \
    --format="value(spec.template.spec.serviceAccountName)" 2>/dev/null || true)
fi

# If serviceAccountName is not set, Cloud Run uses the Compute Engine default service account
if [ -z "${ATTACHED_SA}" ]; then
  PROJ_NUM=$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)" 2>/dev/null || true)
  if [ -n "$PROJ_NUM" ]; then
    ATTACHED_SA="${PROJ_NUM}-compute@developer.gserviceaccount.com"
  fi
fi

if [ -z "${ATTACHED_SA}" ]; then
  echo -e "${YELLOW}Could not auto-detect service account for '${TARGET_SERVICE}'.${NC}"
  read -r -p "Enter service account email: " ATTACHED_SA
fi

echo -e "--> Service Account  : ${GREEN}${ATTACHED_SA}${NC}"

# --- 6. Download the Service Account Key JSON ---
echo -e "\n${YELLOW}[4/4] Generating and Downloading Key JSON for '${TARGET_SERVICE}'...${NC}"

if [ -z "${KEY_FILE}" ]; then
  DEFAULT_KEY_FILE="${TARGET_SERVICE}-service-account.json"
  read -r -p "Enter output filename [default: ${DEFAULT_KEY_FILE}]: " input_key
  KEY_FILE="${input_key:-${DEFAULT_KEY_FILE}}"
fi

if [ -f "${KEY_FILE}" ]; then
  echo -e "${YELLOW}[WARN] Existing key file '${KEY_FILE}' found. Backing up to '${KEY_FILE}.bak'...${NC}"
  mv -f "${KEY_FILE}" "${KEY_FILE}.bak"
fi

gcloud iam service-accounts keys create "${KEY_FILE}" \
  --iam-account="${ATTACHED_SA}" \
  --project="${PROJECT_ID}"

chmod 600 "${KEY_FILE}" 2>/dev/null || true
FULL_KEY_PATH="$(pwd)/${KEY_FILE}"

echo -e "\n${GREEN}========================================================================${NC}"
echo -e "${GREEN} SUCCESS: Service Account Key Downloaded!${NC}"
echo -e "${GREEN}========================================================================${NC}"
echo -e " Service Name    : ${BOLD}${TARGET_SERVICE}${NC}"
echo -e " Service URL     : ${CYAN}${SELECTED_URL:-N/A}${NC}"
echo -e " Service Account : ${ATTACHED_SA}"
echo -e " Key JSON Saved  : ${GREEN}${FULL_KEY_PATH}${NC}"
echo ""
echo -e "${CYAN}------------------------------------------------------------------------${NC}"
echo -e "${BOLD}HOW TO ACCESS / CALL THIS CLOUD RUN SERVICE USING THIS KEY:${NC}"
echo -e "${CYAN}------------------------------------------------------------------------${NC}"
echo -e " 1. Set environment variable in your script / app:"
echo -e "    ${BOLD}export GOOGLE_APPLICATION_CREDENTIALS=\"${FULL_KEY_PATH}\"${NC}"
echo ""
echo -e " 2. If this Cloud Run service requires authentication, generate an Identity Token:"
echo -e "    ${BOLD}gcloud auth activate-service-account --key-file=\"${FULL_KEY_PATH}\"${NC}"
if [ -n "${SELECTED_URL}" ]; then
  echo -e "    ${BOLD}TOKEN=\$(gcloud auth print-identity-token --audiences=\"${SELECTED_URL}\")${NC}"
  echo -e "    ${BOLD}curl -H \"Authorization: Bearer \$TOKEN\" ${SELECTED_URL}/api/healthz${NC}"
else
  echo -e "    ${BOLD}TOKEN=\$(gcloud auth print-identity-token --audiences=\"<SERVICE_URL>\")${NC}"
fi
echo ""
echo -e " 3. Your CLI session remains logged in as:"
echo -e "    ${GREEN}${RESTORE_ACCOUNT}${NC}"
echo -e "${GREEN}========================================================================${NC}"
