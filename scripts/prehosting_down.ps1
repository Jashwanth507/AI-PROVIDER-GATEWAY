# Stop the pre-hosting stack WITHOUT deleting data volumes.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot/..
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is not available on PATH; nothing to stop via Compose."
}
# No -v flag: redis-data/prometheus-data volumes are preserved by design.
docker compose -f compose.prehosting.yml down
