# Verify a staging backup artifact: SHA-256 sidecar + basic SQL sanity.
param(
    [Parameter(Mandatory = $true)][string]$BackupFile
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $BackupFile)) { throw "Backup file not found: $BackupFile" }
$sidecar = "$BackupFile.sha256"
if (-not (Test-Path $sidecar)) { throw "Missing checksum sidecar: $sidecar" }
$expected = ((Get-Content $sidecar -Raw).Trim() -split '\s+')[0].ToLower()
$actual = (Get-FileHash $BackupFile -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $expected) { throw "SHA-256 mismatch for $BackupFile" }
$size = (Get-Item $BackupFile).Length
if ($size -le 0) { throw "Backup file is empty" }
$content = Get-Content $BackupFile -Raw
if ($content -notmatch 'CREATE TABLE') { throw "Backup does not look like a pg_dump SQL file (no CREATE TABLE)" }
Write-Host "backup verified: $BackupFile ($size bytes, sha256 OK)"
