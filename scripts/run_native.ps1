param(
    [string]$PythonPath = "",
    [string]$HostAddress = "127.0.0.1",
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [ValidateRange(1, 32)]
    [int]$Workers = 1,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$scriptRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $scriptRoot

if ([string]::IsNullOrWhiteSpace($PythonPath)) {
    $PythonPath = Join-Path $scriptRoot ".venv\Scripts\python.exe"
}
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "Python executable not found at '$PythonPath'. Create the virtual environment first."
}

if ($env:ROAMLY_ENV -ne "production") {
    throw "ROAMLY_ENV must be set to 'production' before starting the native service."
}

$requiredEnvironment = @(
    "SECRET_KEY",
    "ROAMLY_ADMIN_TOKEN",
    "ROAMLY_CONTACT_EMAIL",
    "ROAMLY_ALLOWED_HOSTS"
)
foreach ($environmentName in $requiredEnvironment) {
    $environmentValue = [Environment]::GetEnvironmentVariable($environmentName)
    if ([string]::IsNullOrWhiteSpace($environmentValue)) {
        throw "$environmentName must be set before starting the native service."
    }
}
if ($env:ROAMLY_SECURE_COOKIES -ne "1") {
    throw "ROAMLY_SECURE_COOKIES must be set to '1' for a production service."
}

Write-Host "Roamly native production configuration is valid."
Write-Host "Working directory: $scriptRoot"
Write-Host "Bind address: $HostAddress`:$Port"
Write-Host "Workers: $Workers"

if ($CheckOnly) {
    exit 0
}

$env:PYTHONUNBUFFERED = "1"
$uvicornArguments = @(
    "-m", "uvicorn", "app:app",
    "--host", $HostAddress,
    "--port", $Port.ToString(),
    "--workers", $Workers.ToString()
)
& $PythonPath @uvicornArguments
exit $LASTEXITCODE
