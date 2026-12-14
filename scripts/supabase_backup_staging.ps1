# Create a logical backup (pg_dump) of the STAGING database only.
# Writes backups/staging-<timestamp>.sql + .sha256 + .manifest.txt.
# Production host guard: refuses when staging host equals backend/.env DB_HOST.
param(
    [string]$EnvFile = ".env.staging",
    [string]$PgBinDir = "",
    [string]$OutDir = "backups"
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
    if ($prodHost -and $cfg.STAGING_DB_HOST -eq ($prodHost -split '=',2)[1].Trim()) {
        throw "Refusing: staging host equals production DB host"
    }
}
$pgdump = "pg_dump"
if ($PgBinDir) { $pgdump = Join-Path $PgBinDir "pg_dump.exe" }
if (-not (Get-Command $pgdump -ErrorAction SilentlyContinue)) { throw "pg_dump not found (set -PgBinDir)" }

if (-not [IO.Path]::IsPathRooted($OutDir)) { $OutDir = Join-Path $repoRoot $OutDir }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$dumpFile = Join-Path $OutDir "staging-$stamp.sql"

$env:PGPASSWORD = $cfg.STAGING_DB_PASSWORD
& $pgdump -h $cfg.STAGING_DB_HOST -p $cfg.STAGING_DB_PORT -U $cfg.STAGING_DB_USER `
    -d $cfg.STAGING_DB_NAME -f $dumpFile
$code = $LASTEXITCODE
Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
if ($code -ne 0) { throw "pg_dump failed with exit code $code" }

$hash = (Get-FileHash $dumpFile -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path $dumpFile -Leaf)" | Set-Content "$dumpFile.sha256" -Encoding ascii
$size = (Get-Item $dumpFile).Length
@(
    "timestamp=$(Get-Date -Format o)"
    "source_host=$($cfg.STAGING_DB_HOST)"
    "source_db=$($cfg.STAGING_DB_NAME)"
    "type=logical-pg_dump"
    "size_bytes=$size"
    "sha256=$hash"
) | Set-Content "$dumpFile.manifest.txt" -Encoding ascii
Write-Host "backup created: $dumpFile ($size bytes, sha256 recorded)"
