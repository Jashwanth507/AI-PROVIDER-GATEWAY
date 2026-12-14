# Probe local pre-hosting endpoints. Override with -BaseUrl / -PrometheusUrl.
param(
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [string]$PrometheusUrl = "http://127.0.0.1:9090"
)
$ErrorActionPreference = "Stop"
Write-Host "== /health/live =="
Invoke-RestMethod "$BaseUrl/health/live" | ConvertTo-Json -Compress
Write-Host "== /health/ready =="
Invoke-RestMethod "$BaseUrl/health/ready" | ConvertTo-Json -Compress
Write-Host "== prometheus targets (if running) =="
try {
    $targets = Invoke-RestMethod "$PrometheusUrl/api/v1/targets"
    $targets.data.activeTargets | ForEach-Object { "$($_.labels.job) health=$($_.health) url=$($_.scrapeUrl)" }
} catch {
    Write-Host "Prometheus not reachable at $PrometheusUrl"
}
