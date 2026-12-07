$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root
$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv $venv
}
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

$mock = Start-Process -FilePath $python -ArgumentList @(
    "-m", "uvicorn", "mock_server.main:app", "--host", "127.0.0.1", "--port", "8000"
) -WindowStyle Hidden -PassThru
$agent = Start-Process -FilePath $python -ArgumentList @(
    "-m", "uvicorn", "agent.api:app", "--host", "127.0.0.1", "--port", "8081"
) -WindowStyle Hidden -PassThru
Write-Host "Mock API: http://127.0.0.1:8000"
Write-Host "Agent UI: http://127.0.0.1:8081/ui/"
Write-Host "Press Ctrl+C to stop both servers."
try {
    while (-not $mock.HasExited -and -not $agent.HasExited) { Start-Sleep -Seconds 1 }
} finally {
    foreach ($process in @($agent, $mock)) {
        if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
    }
}
