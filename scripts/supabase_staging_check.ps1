# Supabase staging connectivity + migration-state check.
# Reads STAGING_DB_* from .env.staging (gitignored). Refuses to run when the
# staging host matches the production DB host in backend/.env.
param(
    [string]$EnvFile = ".env.staging",
    [string]$PgBinDir = ""
)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path $PSScriptRoot -Parent
if (-not [IO.Path]::IsPathRooted($EnvFile)) { $EnvFile = Join-Path $repoRoot $EnvFile }
if (-not (Test-Path $EnvFile)) { throw "Missing staging env file: $EnvFile (copy .env.staging.example)" }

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
    if ($prodHost -and $cfg.STAGING_DB_HOST -eq ($prodHost -split '=',2)[1].Trim()) {
        throw "Refusing: staging host equals production DB host (staging must be a separate project)"
    }
}
Write-Host "staging target: host=$($cfg.STAGING_DB_HOST) port=$($cfg.STAGING_DB_PORT) db=$($cfg.STAGING_DB_NAME) user=$($cfg.STAGING_DB_USER)"

$psql = "psql"
if ($PgBinDir) { $psql = Join-Path $PgBinDir "psql.exe" }
if (-not (Get-Command $psql -ErrorAction SilentlyContinue)) { throw "psql not found (set -PgBinDir or install PostgreSQL client tools)" }

$env:PGPASSWORD = $cfg.STAGING_DB_PASSWORD
$ssl = $cfg["STAGING_DB_SSLMODE"]; if (-not $ssl) { $ssl = "require" }
& $psql -h $cfg.STAGING_DB_HOST -p $cfg.STAGING_DB_PORT -U $cfg.STAGING_DB_USER -d $cfg.STAGING_DB_NAME `
    -v ON_ERROR_STOP=1 -c "SELECT version();" -c "SELECT current_database(), current_user;" `
    -c "SELECT version_num FROM alembic_version;"
if ($LASTEXITCODE -ne 0) { throw "staging connectivity check failed" }
Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
Write-Host "staging check OK"
