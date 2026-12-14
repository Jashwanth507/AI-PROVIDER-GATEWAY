# Restore a staging backup into an explicitly named ISOLATED target database.
# Guards: target name must contain "test", must differ from the staging source
# database, and an existing target is dropped only with -Force.
param(
    [Parameter(Mandatory = $true)][string]$BackupFile,
    [Parameter(Mandatory = $true)][string]$TargetDatabase,
    [string]$EnvFile = ".env.staging",
    [string]$PgBinDir = "",
    [switch]$Force
)
$ErrorActionPreference = "Stop"
if ($TargetDatabase -notmatch 'test') { throw "Refusing: target database name must contain 'test'" }
$repoRoot = Split-Path $PSScriptRoot -Parent
if (-not [IO.Path]::IsPathRooted($EnvFile)) { $EnvFile = Join-Path $repoRoot $EnvFile }
if (-not (Test-Path $EnvFile)) { throw "Missing staging env file: $EnvFile" }
$cfg = @{}
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^(STAGING_DB_[A-Z_]+)=(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
}
if ($TargetDatabase -eq $cfg.STAGING_DB_NAME) { throw "Refusing: target equals source staging database" }
if (-not (Test-Path $BackupFile)) { throw "Backup file not found: $BackupFile" }

$psql = "psql"
if ($PgBinDir) { $psql = Join-Path $PgBinDir "psql.exe" }
if (-not (Get-Command $psql -ErrorAction SilentlyContinue)) { throw "psql not found (set -PgBinDir)" }

$env:PGPASSWORD = $cfg.STAGING_DB_PASSWORD
$exists = & $psql -h $cfg.STAGING_DB_HOST -p $cfg.STAGING_DB_PORT -U $cfg.STAGING_DB_USER -d postgres `
    -t -A -c "SELECT 1 FROM pg_database WHERE datname = '$TargetDatabase';"
if ($exists -match '1') {
    if (-not $Force) {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        throw "Target database '$TargetDatabase' already exists. Re-run with -Force to drop and recreate it (isolated test target only)."
    }
    & $psql -h $cfg.STAGING_DB_HOST -p $cfg.STAGING_DB_PORT -U $cfg.STAGING_DB_USER -d postgres `
        -v ON_ERROR_STOP=1 -c "DROP DATABASE $TargetDatabase;"
    if ($LASTEXITCODE -ne 0) { throw "Failed to drop existing target database" }
}
& $psql -h $cfg.STAGING_DB_HOST -p $cfg.STAGING_DB_PORT -U $cfg.STAGING_DB_USER -d postgres `
    -v ON_ERROR_STOP=1 -c "CREATE DATABASE $TargetDatabase;"
if ($LASTEXITCODE -ne 0) { throw "Failed to create target database" }

& $psql -h $cfg.STAGING_DB_HOST -p $cfg.STAGING_DB_PORT -U $cfg.STAGING_DB_USER -d $TargetDatabase `
    -v ON_ERROR_STOP=1 -f $BackupFile
$code = $LASTEXITCODE
Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
if ($code -ne 0) { throw "Restore failed with exit code $code (target partially restored; inspect before retrying)" }
Write-Host "restore complete into isolated target: $TargetDatabase"
Write-Host "next: run scripts/supabase_financial_integrity_check.ps1 -TargetDatabase $TargetDatabase"
