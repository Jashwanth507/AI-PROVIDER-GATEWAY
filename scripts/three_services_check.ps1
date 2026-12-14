# Three-services staging config check (Razorpay / Redis / Alert).
# Loads backend/.env.staging (gitignored) into the process environment
# without printing values, then runs scripts/three_services_check.py.
# Refuses to run if a staging DB_HOST equals the production DB_HOST.
param(
    [string]$EnvFile = "backend/.env.staging",
    [string]$Python = "backend/.venv/Scripts/python.exe"
)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path $PSScriptRoot -Parent
if (-not [IO.Path]::IsPathRooted($EnvFile)) { $EnvFile = Join-Path $repoRoot $EnvFile }
if (-not (Test-Path $EnvFile)) { throw "Missing staging env file: $EnvFile (copy backend/.env.staging.example)" }
if (-not [IO.Path]::IsPathRooted($Python)) { $Python = Join-Path $repoRoot $Python }

$allowed = @("RAZORPAY_KEY_ID","RAZORPAY_KEY_SECRET","RAZORPAY_WEBHOOK_SECRET","REDIS_URL","ALERT_WEBHOOK_URL","RATE_LIMIT_ENABLED","RATE_LIMIT_STORE_FAILURE_POLICY")
$loaded = @{}
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=(.*)$' -and $allowed -contains $Matches[1]) {
        $loaded[$Matches[1]] = $Matches[2].Trim()
        Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2].Trim()
    }
    if ($_ -match '^DB_HOST=(.*)$') { $loaded["DB_HOST"] = $Matches[1].Trim() }
}
$prodEnv = Join-Path $repoRoot "backend/.env"
if (Test-Path $prodEnv -and $loaded["DB_HOST"]) {
    $prodHost = (Get-Content $prodEnv | Where-Object { $_ -match '^DB_HOST=(.*)$' } | Select-Object -First 1)
    if ($prodHost -and $loaded["DB_HOST"] -eq ($prodHost -split '=',2)[1].Trim()) {
        throw "Refusing: staging DB_HOST equals production DB_HOST"
    }
}
Write-Host "staging env loaded from $EnvFile (values not printed)"
& $Python (Join-Path $PSScriptRoot "three_services_check.py")
exit $LASTEXITCODE
