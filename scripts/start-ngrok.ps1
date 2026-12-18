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

$demoMode = $env:DEMO_MODE
if (-not $demoMode) {
    $dotenvPath = Join-Path $repoRoot ".env"
    if (Test-Path $dotenvPath) {
        $demoSetting = Select-String -Path $dotenvPath -Pattern '^\s*DEMO_MODE\s*=\s*(.*?)\s*$' |
            Select-Object -First 1
        if ($demoSetting) {
            $demoMode = $demoSetting.Matches[0].Groups[1].Value.Trim().Trim('"').Trim("'")
        }
    }
}
if ($demoMode -notmatch '^(?i:true|false)$') {
    throw "Set DEMO_MODE=true or DEMO_MODE=false in the repository .env file."
}
if ($demoMode -ine "true") {
    throw "Passwordless evaluator access is disabled. Set DEMO_MODE=true in .env to launch the public demo."
}

$demoMode = "true"
$databasePath = Join-Path $env:TEMP "triageai-evaluator-$([guid]::NewGuid().ToString('N')).db"
if (Test-Path $databasePath) {
    throw "The generated evaluator database path already exists; refusing to reuse it."
}
$secretKey = python -c "import secrets; print(secrets.token_urlsafe(48))"

$env:APP_ENV = "production"
$env:DEMO_MODE = $demoMode
$env:TRIAGE_SECRET_KEY = $secretKey
$env:TRIAGE_DATABASE_PATH = $databasePath
$env:TRIAGE_TRUST_PROXY = "1"

Set-Location $backendDir
$flaskJob = $null
try {
    $flaskJob = Start-Job -ArgumentList $backendDir,$env:APP_ENV,$env:DEMO_MODE,$env:TRIAGE_SECRET_KEY,$env:TRIAGE_DATABASE_PATH,$env:TRIAGE_TRUST_PROXY -ScriptBlock {
    param($workDir, $appEnv, $demoMode, $secretKey, $databasePath, $trustProxy)
    Set-Location $workDir
    $env:APP_ENV = $appEnv
    $env:DEMO_MODE = $demoMode
    $env:TRIAGE_SECRET_KEY = $secretKey
    $env:TRIAGE_DATABASE_PATH = $databasePath
    $env:TRIAGE_TRUST_PROXY = $trustProxy
    python -m flask --app app:create_app run --host 127.0.0.1 --port 5001
}
    $deadline = (Get-Date).AddSeconds(30)
    $health = $null
    while ((Get-Date) -lt $deadline) {
        if ($flaskJob.State -ne "Running") {
            Receive-Job $flaskJob
            throw "Flask exited before becoming ready."
        }
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:5001/api/health" -TimeoutSec 2
            break
        }
        catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $health) {
        throw "Flask did not become ready within 30 seconds."
    }
    Write-Output ("Flask is ready: " + $health.status)
    ngrok http 5001
}
finally {
    if ($flaskJob) {
        Stop-Job $flaskJob -ErrorAction SilentlyContinue
        Remove-Job $flaskJob -Force -ErrorAction SilentlyContinue
    }
    foreach ($path in @($databasePath, "$databasePath-wal", "$databasePath-shm")) {
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Force
        }
    }
    Write-Output "Tunnel stopped and Flask demo server closed."
}
