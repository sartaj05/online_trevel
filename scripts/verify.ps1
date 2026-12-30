$ErrorActionPreference = "Stop"

Write-Host "Running unit tests..."
python -m unittest discover -s tests -v

Write-Host "Compiling Python modules..."
python -m compileall -q app.py travel_app tests

Write-Host "Checking native FastAPI OpenAPI surface..."
python -c "from app import app; assert '/api/v2/destinations' in app.openapi()['paths']; assert '/health/ready' in app.openapi()['paths']; print('FastAPI OpenAPI surface is ready.')"

if (Get-Command ruff -ErrorAction SilentlyContinue) {
    Write-Host "Running Ruff..."
    ruff check app.py travel_app tests
} else {
    Write-Host "Ruff not installed; skipping lint step."
}

Write-Host "Checking Git whitespace..."
git diff --check
Write-Host "Verification completed."
