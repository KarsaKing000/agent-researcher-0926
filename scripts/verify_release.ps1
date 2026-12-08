$ErrorActionPreference = "Stop"

$docker = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe"
if (-not (Test-Path $docker)) {
    $docker = "docker"
}

Push-Location (Join-Path $PSScriptRoot "..")
try {
    & $docker compose build agent-api
    & $docker compose up -d agent-api
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:3000/health" -UseBasicParsing
    if ($response.StatusCode -ne 200 -or $response.Content -notmatch '"status":"ok"') {
        throw "Health check failed: $($response.StatusCode) $($response.Content)"
    }
    Write-Output "Release verification passed: $($response.Content)"
}
finally {
    Pop-Location
}
