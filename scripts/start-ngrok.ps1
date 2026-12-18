[CmdletBinding()]
param(
    [string]$NgrokAuthToken,
    [switch]$SetupOnly
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$backendDir = Join-Path $repoRoot "backend"

$ngrok = Get-Command ngrok -ErrorAction SilentlyContinue
if (-not $ngrok) {
    throw "ngrok is not installed or is not on PATH."
}

$token = $NgrokAuthToken
if (-not $token) {
    $token = $env:NGROK_AUTHTOKEN
}

if ($token) {
    & ngrok config add-authtoken $token
    if ($LASTEXITCODE -ne 0) {
        throw "ngrok rejected the auth token."
    }
}

& ngrok config check
if ($LASTEXITCODE -ne 0) {
    throw "ngrok is not configured. Get an auth token from https://dashboard.ngrok.com/get-started/your-authtoken, then run: `$env:NGROK_AUTHTOKEN='<token>'; .\scripts\start-ngrok.ps1"
}

if ($SetupOnly) {
    Write-Output "ngrok setup is complete."
    return
}

$databasePath = Join-Path $backendDir "triageai-tunnel-demo.db"
$secretKey = python -c "import secrets; print(secrets.token_urlsafe(48))"

$env:APP_ENV = "production"
$env:TRIAGE_SECRET_KEY = $secretKey
$env:TRIAGE_DATABASE_PATH = $databasePath
$env:TRIAGE_TRUST_PROXY = "1"

Set-Location $backendDir
if (-not (Test-Path $databasePath)) {
    python -m flask --app app:create_app create-user --email demo-admin@example.test --role admin
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create the synthetic demo account."
    }
}

$flaskJob = Start-Job -ArgumentList $backendDir,$env:APP_ENV,$env:TRIAGE_SECRET_KEY,$env:TRIAGE_DATABASE_PATH,$env:TRIAGE_TRUST_PROXY -ScriptBlock {
    param($workDir, $appEnv, $secretKey, $databasePath, $trustProxy)
    Set-Location $workDir
    $env:APP_ENV = $appEnv
    $env:TRIAGE_SECRET_KEY = $secretKey
    $env:TRIAGE_DATABASE_PATH = $databasePath
    $env:TRIAGE_TRUST_PROXY = $trustProxy
    python -m flask --app app:create_app run --host 127.0.0.1 --port 5001
}

try {
    Start-Sleep -Seconds 2
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:5001/api/health" -TimeoutSec 5
    Write-Output ("Flask is ready: " + $health.status)
    ngrok http 5001
}
finally {
    Stop-Job $flaskJob -ErrorAction SilentlyContinue
    Remove-Job $flaskJob -Force -ErrorAction SilentlyContinue
    Write-Output "Tunnel stopped and Flask demo server closed."
}
