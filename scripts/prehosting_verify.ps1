# Run the pre-hosting verification subset (SQLite fixtures + protocol/payment/
# reliability tests). PostgreSQL concurrency requires WALLET_TEST_DATABASE_URL
# pointing at a DISPOSABLE database — set it before invoking for those tests.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot/../backend
$env:PYTHONDONTWRITEBYTECODE = "1"
if (-not (Test-Path .venv\Scripts\python.exe)) {
    throw "backend/.venv not found — create it with: python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt"
}
& .\.venv\Scripts\python.exe -m pytest tests/test_protocols.py tests/test_payments.py tests/test_prehosting.py tests/test_reliability.py tests/test_analytics.py -p no:cacheprovider -q
