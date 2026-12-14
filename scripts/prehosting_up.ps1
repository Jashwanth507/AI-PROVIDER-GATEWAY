# Start the pre-hosting stack (app + redis + prometheus) via Docker Compose.
# Requires Docker Desktop/Engine and a filled .env.staging (see .env.staging.example).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot/..
if (-not (Test-Path .env.staging)) {
    throw "Missing .env.staging — copy .env.staging.example to .env.staging and fill staging secrets locally."
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is not available on PATH. Install Docker Desktop, or run the local-process staging verification instead (docs/pre-hosting-operator-guide.md)."
}
docker compose -f compose.prehosting.yml up -d --build
docker compose -f compose.prehosting.yml ps
