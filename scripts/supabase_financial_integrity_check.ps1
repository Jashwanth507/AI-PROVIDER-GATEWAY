# Financial/ledger integrity check against staging (or a restored target).
# SELECT-only via scripts/supabase_financial_check.py. Optional
# -TargetDatabase overrides STAGING_DB_NAME (must contain "test").
param(
    [string]$EnvFile = ".env.staging",
    [string]$TargetDatabase = "",
    [string]$Python = ".venv\Scripts\python.exe"
)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path $PSScriptRoot -Parent
if (-not [IO.Path]::IsPathRooted($EnvFile)) { $EnvFile = Join-Path $repoRoot $EnvFile }
if (-not (Test-Path $EnvFile)) { throw "Missing staging env file: $EnvFile" }
$cfg = @{}
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^(STAGING_DB_[A-Z_]+)=(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
}
foreach ($k in @("STAGING_DB_HOST","STAGING_DB_PORT","STAGING_DB_NAME","STAGING_DB_USER","STAGING_DB_PASSWORD")) {
    if (-not $cfg[$k]) { throw "Missing $k in staging env file" }
}
$prodEnv = Join-Path $repoRoot "backend/.env"
if (Test-Path $prodEnv) {
    $prodHost = (Get-Content $prodEnv | Where-Object { $_ -match '^DB_HOST=(.*)$' } | Select-Object -First 1)
    $prodName = (Get-Content $prodEnv | Where-Object { $_ -match '^DB_NAME=(.*)$' } | Select-Object -First 1)
    $targetName = if ($TargetDatabase) { $TargetDatabase } else { $cfg.STAGING_DB_NAME }
    $prodHostVal = if ($prodHost) { ($prodHost -split '=',2)[1].Trim() } else { "" }
    $prodNameVal = if ($prodName) { ($prodName -split '=',2)[1].Trim() } else { "" }
    if ($cfg.STAGING_DB_HOST -eq $prodHostVal -and $targetName -eq $prodNameVal) {
        throw "Refusing: target matches production host+database"
    }
}
if ($TargetDatabase -and $TargetDatabase -notmatch 'test') {
    throw "Refusing: -TargetDatabase must contain 'test'"
}
$env:DB_HOST = $cfg.STAGING_DB_HOST
$env:DB_PORT = $cfg.STAGING_DB_PORT
$env:DB_NAME = if ($TargetDatabase) { $TargetDatabase } else { $cfg.STAGING_DB_NAME }
$env:DB_USER = $cfg.STAGING_DB_USER
$env:DB_PASSWORD = $cfg.STAGING_DB_PASSWORD
$env:DB_SSLMODE = $cfg["STAGING_DB_SSLMODE"]; if (-not $env:DB_SSLMODE) { $env:DB_SSLMODE = "require" }
Write-Host "integrity check target: host=$($env:DB_HOST) db=$($env:DB_NAME) (credentials not printed)"
& $Python (Join-Path $PSScriptRoot "supabase_financial_check.py")
exit $LASTEXITCODE
