# =================================================================================
# CLOUD RUN SERVICE ACCOUNT KEY DOWNLOADER & ACCESS TOOL (POWERSHELL)
# =================================================================================
# 1. Finds your Google Cloud Project
# 2. Lists all Cloud Run Services in that project and lets you SELECT one
# 3. Automatically finds the Service Account attached to that Cloud Run Service
# 4. Downloads the Service Account JSON key for that specific service
# 5. Explains how to authenticate and access that Cloud Run service
# 6. Restores your original user login so your CLI is never hijacked
# =================================================================================

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$ProjectID = "",

    [Parameter(Position = 1)]
    [string]$Service = "",

    [string]$KeyFile = ""
)

$ErrorActionPreference = "Stop"

Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host " Google Cloud Run - Service Account Downloader & Access Manager" -ForegroundColor Cyan
Write-Host "========================================================================" -ForegroundColor Cyan

# --- 1. Check gcloud CLI ---
if (-not (Get-Command "gcloud" -ErrorAction SilentlyContinue)) {
    Write-Host "`n[ERROR] 'gcloud' CLI was not found in PATH." -ForegroundColor Red
    Write-Host "Please install Google Cloud SDK: https://cloud.google.com/sdk/docs/install" -ForegroundColor Yellow
    exit 1
}

# --- 2. Ensure User Login (Prioritize Human User Accounts) ---
Write-Host "`n[1/4] Checking Google Cloud Authentication..." -ForegroundColor Yellow

$allAccounts = @(& gcloud auth list --format="value(account)" 2>$null | Where-Object { $_ -and $_.Trim() } | ForEach-Object { $_.Trim() })
$humanAccounts = @($allAccounts | Where-Object { $_ -notlike "*gserviceaccount.com*" })
$activeAccount = ((& gcloud auth list --filter="status:ACTIVE" --format="value(account)" 2>$null) -join "").Trim()

# If the active account is a service account, auto-switch back to human account
if ($activeAccount -like "*gserviceaccount.com*" -and $humanAccounts.Count -gt 0) {
    $firstHuman = $humanAccounts[0]
    Write-Host "Notice: Current session was set to service account '$activeAccount'." -ForegroundColor Yellow
    Write-Host "Switching back to human user: $firstHuman..." -ForegroundColor Green
    & gcloud config set account $firstHuman | Out-Null
    $activeAccount = $firstHuman
}

if ([string]::IsNullOrWhiteSpace($activeAccount)) {
    Write-Host "[WARN] No active Google Cloud account detected." -ForegroundColor Yellow
    $doLogin = Read-Host "Would you like to log in now using 'gcloud auth login'? [Y/n]"
    if ([string]::IsNullOrWhiteSpace($doLogin) -or $doLogin -match "^[Yy]") {
        & gcloud auth login
        $activeAccount = ((& gcloud auth list --filter="status:ACTIVE" --format="value(account)" 2>$null) -join "").Trim()
    }
}

if ([string]::IsNullOrWhiteSpace($activeAccount)) {
    Write-Host "`n[ERROR] An authenticated gcloud session is required. Exiting." -ForegroundColor Red
    exit 1
}
Write-Host "--> Logged in as: $activeAccount" -ForegroundColor Green

# --- 3. Determine Project ID ---
Write-Host "`n[2/4] Selecting Google Cloud Project..." -ForegroundColor Yellow
$currentGcpProject = ((& gcloud config get-value project 2>$null) -join "").Trim()

if ([string]::IsNullOrWhiteSpace($ProjectID)) {
    Write-Host "Available GCP Projects:" -ForegroundColor Magenta
    Write-Host "------------------------------------------------------------------------" -ForegroundColor DarkGray
    $projList = @(& gcloud projects list --format="value(projectId,name)" 2>$null | Where-Object { $_ -and $_.Trim() })
    
    $projArray = @()
    if ($projList.Count -gt 0) {
        for ($i = 0; $i -lt $projList.Count; $i++) {
            $parts = $projList[$i] -split "\t"
            $listedProjectId = $parts[0].Trim()
            $pname = if ($parts.Length -gt 1) { $parts[1].Trim() } else { "" }
            $projArray += $listedProjectId
            Write-Host "  [$($i + 1)] $listedProjectId ($pname)"
        }
        Write-Host "------------------------------------------------------------------------" -ForegroundColor DarkGray

        $defaultIdx = 1
        for ($i = 0; $i -lt $projArray.Count; $i++) {
            if ($projArray[$i] -eq $currentGcpProject) {
                $defaultIdx = $i + 1
                break
            }
        }

        $pChoice = Read-Host "Select project number [1-$($projArray.Count)] or type project ID [default: $defaultIdx]"
        $pChoice = if ([string]::IsNullOrWhiteSpace($pChoice)) { [string]$defaultIdx } else { $pChoice.Trim() }

        if ($pChoice -match '^\d+$' -and [int]$pChoice -ge 1 -and [int]$pChoice -le $projArray.Count) {
            $ProjectID = $projArray[[int]$pChoice - 1]
        } else {
            $ProjectID = $pChoice
        }
    } else {
        $defaultProj = if (-not [string]::IsNullOrWhiteSpace($currentGcpProject)) { $currentGcpProject } else { "machcon" }
        $inputProj = Read-Host "Enter Target Project ID [default: $defaultProj]"
        $ProjectID = if (-not [string]::IsNullOrWhiteSpace($inputProj)) { $inputProj.Trim() } else { $defaultProj }
    }
}

Write-Host "--> Selected Project: $ProjectID" -ForegroundColor Green
& gcloud config set project $ProjectID | Out-Null

# --- 4. Query Cloud Run Services & Let User Select ---
Write-Host "`n[3/4] Finding Cloud Run Services in '$ProjectID'..." -ForegroundColor Yellow

$rawServicesJson = (& gcloud run services list --project=$ProjectID --format="json" 2>$null) -join "`n"
$services = @()
try {
    if (-not [string]::IsNullOrWhiteSpace($rawServicesJson)) {
        $parsed = $rawServicesJson | ConvertFrom-Json
        if ($parsed -is [System.Array]) { $services = $parsed }
        elseif ($parsed) { $services = @($parsed) }
    }
} catch { }

$selectedServiceObj = $null

if ($services.Count -eq 0) {
    Write-Host "[WARN] No Cloud Run services found in project '$ProjectID'." -ForegroundColor Yellow
    $manualSvc = Read-Host "Enter Cloud Run service name manually (or press Enter to exit)"
    if ([string]::IsNullOrWhiteSpace($manualSvc)) {
        Write-Host "Exiting."
        exit 0
    }
    $Service = $manualSvc.Trim()
} else {
    Write-Host "Found $($services.Count) Cloud Run service(s) in '$ProjectID':"
    Write-Host "------------------------------------------------------------------------" -ForegroundColor DarkGray
    for ($i = 0; $i -lt $services.Count; $i++) {
        $svc = $services[$i]
        $sName = $svc.metadata.name
        $sRegion = $svc.region
        $sUrl = $svc.status.url
        $sSa = $svc.spec.template.spec.serviceAccountName
        if ([string]::IsNullOrWhiteSpace($sSa)) { $sSa = "(Default Compute Service Account)" }
        
        Write-Host "  [$($i + 1)] $sName | Region: $sRegion | URL: $sUrl" -ForegroundColor Cyan
        Write-Host "      Attached Service Account: $sSa" -ForegroundColor Gray
    }
    Write-Host "------------------------------------------------------------------------" -ForegroundColor DarkGray

    if ([string]::IsNullOrWhiteSpace($Service)) {
        $choice = Read-Host "Select Cloud Run service [1-$($services.Count)] [default: 1]"
        $choice = if ([string]::IsNullOrWhiteSpace($choice)) { "1" } else { $choice.Trim() }

        if ($choice -match '^\d+$' -and [int]$choice -ge 1 -and [int]$choice -le $services.Count) {
            $selectedServiceObj = $services[[int]$choice - 1]
            $Service = $selectedServiceObj.metadata.name
        } else {
            $Service = $choice
        }
    } else {
        foreach ($svc in $services) {
            if ($svc.metadata.name -eq $Service) {
                $selectedServiceObj = $svc
                break
            }
        }
    }
}

$serviceRegion = if ($selectedServiceObj) { $selectedServiceObj.region } else { "asia-south1" }
$serviceUrl = if ($selectedServiceObj) { $selectedServiceObj.status.url } else { "" }
$attachedSa = if ($selectedServiceObj) { $selectedServiceObj.spec.template.spec.serviceAccountName } else { "" }

Write-Host "--> Selected Service : $Service" -ForegroundColor Green
if ($serviceRegion) { Write-Host "--> Region           : $serviceRegion" -ForegroundColor Gray }
if ($serviceUrl) { Write-Host "--> Live Service URL : $serviceUrl" -ForegroundColor Cyan }

# --- 5. Determine the Exact Service Account for this Cloud Run Service ---
if ([string]::IsNullOrWhiteSpace($attachedSa)) {
    $attachedSa = ((& gcloud run services describe $Service --project=$ProjectID --region=$serviceRegion --format="value(spec.template.spec.serviceAccountName)" 2>$null) -join "").Trim()
}

if ([string]::IsNullOrWhiteSpace($attachedSa)) {
    $projNum = ((& gcloud projects describe $ProjectID --format="value(projectNumber)" 2>$null) -join "").Trim()
    if (-not [string]::IsNullOrWhiteSpace($projNum)) {
        $attachedSa = "${projNum}-compute@developer.gserviceaccount.com"
    }
}

if ([string]::IsNullOrWhiteSpace($attachedSa)) {
    Write-Host "Could not auto-detect service account for '$Service'." -ForegroundColor Yellow
    $inputSa = Read-Host "Enter service account email"
    $attachedSa = $inputSa.Trim()
}

Write-Host "--> Service Account  : $attachedSa" -ForegroundColor Green

# --- 6. Download the Service Account Key JSON ---
Write-Host "`n[4/4] Generating and Downloading Key JSON for '$Service'..." -ForegroundColor Yellow

if ([string]::IsNullOrWhiteSpace($KeyFile)) {
    $defaultKeyFile = "${Service}-service-account.json"
    $inputKey = Read-Host "Enter output filename [default: $defaultKeyFile]"
    $KeyFile = if (-not [string]::IsNullOrWhiteSpace($inputKey)) { $inputKey.Trim() } else { $defaultKeyFile }
}

if (Test-Path -LiteralPath $KeyFile) {
    $bakFile = "$KeyFile.bak"
    Write-Host "[WARN] Existing key file '$KeyFile' found. Backing up to '$bakFile'..." -ForegroundColor Yellow
    Move-Item -LiteralPath $KeyFile -Destination $bakFile -Force
}

& gcloud iam service-accounts keys create $KeyFile `
    --iam-account=$attachedSa `
    --project=$ProjectID

if ($LASTEXITCODE -ne 0) {
    Write-Host "`n[ERROR] Failed to download service account key." -ForegroundColor Red
    exit 1
}

$fullKeyPath = (Resolve-Path $KeyFile).Path

Write-Host "`n========================================================================" -ForegroundColor Green
Write-Host " SUCCESS: Service Account Key Downloaded!" -ForegroundColor Green
Write-Host "========================================================================" -ForegroundColor Green
Write-Host " Service Name    : $Service" -ForegroundColor Green
Write-Host " Service URL     : $(if ($serviceUrl) { $serviceUrl } else { 'N/A' })" -ForegroundColor Cyan
Write-Host " Service Account : $attachedSa" -ForegroundColor Gray
Write-Host " Key JSON Saved  : $fullKeyPath" -ForegroundColor Green
Write-Host ""
Write-Host "------------------------------------------------------------------------" -ForegroundColor Cyan
Write-Host "HOW TO ACCESS / CALL THIS CLOUD RUN SERVICE USING THIS KEY:" -ForegroundColor Cyan
Write-Host "------------------------------------------------------------------------" -ForegroundColor Cyan
Write-Host " 1. Set environment variable in PowerShell:"
Write-Host "    `$env:GOOGLE_APPLICATION_CREDENTIALS = `"$fullKeyPath`"" -ForegroundColor Cyan
Write-Host ""
Write-Host " 2. If this service requires authentication, generate an Identity Token:"
Write-Host "    gcloud auth activate-service-account --key-file=`"$fullKeyPath`"" -ForegroundColor Cyan
if ($serviceUrl) {
    Write-Host "    `$TOKEN = (gcloud auth print-identity-token --audiences=`"$serviceUrl`")" -ForegroundColor Cyan
    Write-Host "    Invoke-RestMethod -Uri `"$serviceUrl/api/healthz`" -Headers @{ Authorization = `"Bearer `$TOKEN`" }" -ForegroundColor Cyan
} else {
    Write-Host "    `$TOKEN = (gcloud auth print-identity-token --audiences=`"<SERVICE_URL>`")" -ForegroundColor Cyan
}
Write-Host ""
Write-Host " 3. Your CLI session remains logged in as:"
Write-Host "    $activeAccount" -ForegroundColor Green
Write-Host "========================================================================" -ForegroundColor Green
