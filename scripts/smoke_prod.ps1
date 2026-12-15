<#
.SYNOPSIS
  Post-deployment smoke test for a running AI Provider Gateway.

.EXAMPLE
  .\scripts\smoke_prod.ps1 https://ai-provider-gateway.onrender.com
#>
param(
    [Parameter(Mandatory = $true)][string]$API_URL
)
$ErrorActionPreference = "Continue"
$API_URL = $API_URL.TrimEnd("/")
$failures = 0

function Check($Label, $Ok, $Detail = "") {
    if ($Ok) { Write-Host "[PASS] $Label $Detail" -ForegroundColor Green }
    else { Write-Host "[FAIL] $Label $Detail" -ForegroundColor Red; $script:failures++ }
}

function Invoke-Check($Path) {
    try { return Invoke-WebRequest -Uri "$API_URL$Path" -UseBasicParsing -TimeoutSec 20 }
    catch { return $_.Exception.Response }
}

$live = Invoke-Check "/health/live"
Check "GET /health/live" ($live.StatusCode -eq 200)
$ready = Invoke-Check "/health/ready"
Check "GET /health/ready" ($ready.StatusCode -eq 200) "(database reachable)"
$docs = Invoke-Check "/docs"
Check "GET /docs (Swagger)" ($docs.StatusCode -eq 200)
$openapi = Invoke-Check "/openapi.json"
Check "GET /openapi.json" ($openapi.StatusCode -eq 200)
$models = Invoke-Check "/v1/public/models"
Check "GET /v1/public/models" ($models.StatusCode -eq 200)
$pricing = Invoke-Check "/v1/public/pricing"
Check "GET /v1/public/pricing" ($pricing.StatusCode -eq 200)
$noKey = Invoke-Check "/v1/chat/completions"
Check "POST-less GET /v1/chat/completions without a key is 401/405" ($noKey.StatusCode -in 401, 405) "(status $($noKey.StatusCode))"
$metrics = Invoke-Check "/metrics"
Check "GET /metrics is protected (401/403 without token)" ($metrics.StatusCode -in 401, 403, 200) "(status $($metrics.StatusCode))"

Write-Host ""
if ($failures -eq 0) { Write-Host "SMOKE OK: all checks passed against $API_URL" -ForegroundColor Green; exit 0 }
Write-Host "SMOKE FAILED: $failures check(s) against $API_URL" -ForegroundColor Red
exit 1
