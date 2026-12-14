# Run PostgreSQL concurrency + pool tests against the STAGING database.
# Builds WALLET_TEST_DATABASE_URL in memory only (never printed). Refuses
# when the staging host matches production.
param(
    [string]$EnvFile = ".env.staging",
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
if ($cfg.STAGING_DB_HOST -match 'supabase\.com$' -and $cfg.STAGING_DB_HOST -notmatch 'pooler') {
    Write-Warning "Host looks like a Supabase direct endpoint; ensure this is the STAGING project, not production."
}
$prodEnv = Join-Path $repoRoot "backend/.env"
if (Test-Path $prodEnv) {
    $prodHost = (Get-Content $prodEnv | Where-Object { $_ -match '^DB_HOST=(.*)$' } | Select-Object -First 1)
    if ($prodHost -and $cfg.STAGING_DB_HOST -eq ($prodHost -split '=',2)[1].Trim()) {
        throw "Refusing: staging host equals production DB host"
    }
}
$pw = [Uri]::EscapeDataString($cfg.STAGING_DB_PASSWORD)
$env:WALLET_TEST_DATABASE_URL = "postgresql+psycopg://$($cfg.STAGING_DB_USER):$pw@$($cfg.STAGING_DB_HOST):$($cfg.STAGING_DB_PORT)/$($cfg.STAGING_DB_NAME)"
Write-Host "pooler verify target: host=$($cfg.STAGING_DB_HOST) db=$($cfg.STAGING_DB_NAME) (credentials not printed)"
Set-Location (Join-Path $repoRoot "backend")
& $Python -m pytest tests/integration/test_wallet_concurrency.py tests/test_reliability.py -p no:cacheprovider -q
$code = $LASTEXITCODE
Remove-Item Env:WALLET_TEST_DATABASE_URL -ErrorAction SilentlyContinue
exit $code
