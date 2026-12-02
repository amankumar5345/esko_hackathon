# scripts/pre_deploy_check.ps1
# Run before pushing to GitHub / deploying to Streamlit Community Cloud.

$ErrorActionPreference = "Stop"
$PythonExe = ".\.venv\Scripts\python.exe"
$Failures = 0

function Write-Check {
    param([string]$Name, [bool]$Passed, [string]$Detail = "")
    if ($Passed) {
        Write-Host "[PASS] $Name" -ForegroundColor Green
        if ($Detail) { Write-Host "       $Detail" -ForegroundColor DarkGray }
    } else {
        Write-Host "[FAIL] $Name" -ForegroundColor Red
        if ($Detail) { Write-Host "       $Detail" -ForegroundColor Yellow }
        $script:Failures++
    }
}

function Invoke-NativeSafe {
    param([scriptblock]$Command)
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Command | Out-Host
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

Write-Host "`n=== Streamlit Community Cloud Pre-Deploy Verification ===" -ForegroundColor Cyan

# 1. Verify virtual environment exists
$VenvOk = Test-Path $PythonExe
Write-Check "Local .venv Python available" $VenvOk $PythonExe
if (-not $VenvOk) { exit 1 }

# 2. Secret & artifact leak check
$TrackedSecrets = git ls-files | Select-String -Pattern '(^|/)\.env$|^\.venv/|\.sqlite$'
$NoLeaks = ($null -eq $TrackedSecrets)
Write-Check "No secrets, .venv, or SQLite DBs tracked by Git" $NoLeaks $(
    if ($NoLeaks) { "Clean git index." } else { "Tracked sensitive files: $($TrackedSecrets -join ', ')" }
)

# 3. Validate requirements.txt for Linux Cloud compatibility
$ReqPath = "requirements.txt"
$ReqExists = Test-Path $ReqPath
$ReqText = if ($ReqExists) { Get-Content $ReqPath -Raw } else { "" }
$BadPkgs = @("pywin32", "pypiwin32", "wmi", "pyreadline3", "pytest", "ruff") | Where-Object {
    $ReqText -match "(?im)^$_\b"
}
$ReqClean = $ReqExists -and ($BadPkgs.Count -eq 0)
Write-Check "requirements.txt is Linux-clean (no Windows/dev-only packages)" $ReqClean $(
    if ($ReqClean) { "All packages compatible with Debian Linux." }
    elseif (-not $ReqExists) { "requirements.txt missing." }
    else { "Remove from requirements.txt: $($BadPkgs -join ', ')" }
)

# 4. Verify Streamlit entrypoint & core modules import cleanly
$ImportExit = Invoke-NativeSafe {
    & $PythonExe -c @"
import logging
logging.getLogger('streamlit.runtime.caching.cache_data_api').setLevel(logging.ERROR)
import app.components.artwork_viewer
import app.components.qa_panel
import app.components.review_table
import app.components.locked_panel
import app.components.dashboard
import app.components.intake
import app.components.regulatory_panel
import app.components.export_center
import app.components.history
import app.components.settings_panel
import app.ui.shell
import src.graph.workflow
import src.export.brief_exporter
"@
}
Write-Check "Core workflow, exporter, and all UI views import cleanly" ($ImportExit -eq 0)

# 5. Run full offline pytest suite
Write-Host "`nRunning offline pytest suite..." -ForegroundColor Cyan
$PytestExit = Invoke-NativeSafe { & $PythonExe -m pytest -q }
Write-Check "Full offline pytest suite passes" ($PytestExit -eq 0)

# 6. Run offline CLI smoke test (verifies dual interrupts + ReportLab PDF export)
Write-Host "`nRunning offline CLI smoke test..." -ForegroundColor Cyan
$SmokeExit = Invoke-NativeSafe { & $PythonExe scripts/run_cli_smoke.py --mock-ingest --auto | Out-Null }
Write-Check "Offline CLI smoke test + PDF/CSV/MD export succeeds" ($SmokeExit -eq 0)

# 7. Check Git branch and working tree status
$Branch = (git rev-parse --abbrev-ref HEAD).Trim()
$BranchOk = ($Branch -eq "main")
Write-Check "Active Git branch is 'main'" $BranchOk "Current branch: $Branch"

$Dirty = git status --porcelain
if ($Dirty) {
    Write-Host "[WARN] Uncommitted local changes detected. Commit and push before deploying:" -ForegroundColor Yellow
    git status --short
} else {
    Write-Check "Git working tree is clean" $true
}

Write-Host "`n=========================================================" -ForegroundColor Cyan
if ($Failures -eq 0) {
    Write-Host "ALL CHECKS PASSED — Ready to push to GitHub and deploy on Streamlit Cloud." -ForegroundColor Green
    exit 0
} else {
    Write-Host "$Failures CHECK(S) FAILED — Fix the items marked [FAIL] before deploying." -ForegroundColor Red
    exit 1
}