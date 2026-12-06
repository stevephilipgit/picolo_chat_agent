# PowerShell script to run picolo-agent locally (without Docker)
# This sets up a virtual environment, installs dependencies, and starts the mock server

# Set the base directory
$baseDir = "."
$venvDir = Join-Path $baseDir "venv"

# Create virtual environment if it doesn't exist
if (-Not (Test-Path $venvDir)) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    python -m venv $venvDir
}

# Activate virtual environment
Write-Host "Activating virtual environment..." -ForegroundColor Cyan
& $venvDir\Scripts\Activate.ps1

# Install dependencies
Write-Host "Installing dependencies..." -ForegroundColor Cyan
pip install -r requirements.txt

# Start the mock server in the background
Write-Host "Starting mock server..." -ForegroundColor Cyan
python -m mock_server.main &

# Wait a moment for the server to start
Start-Sleep -Seconds 2

# Display success message
Write-Host "=== picolo-agent development environment ===" -ForegroundColor Green
Write-Host "Mock API running at http://localhost:8000" -ForegroundColor Green
Write-Host "API docs at http://localhost:8000/docs" -ForegroundColor Green
Write-Host "Press Ctrl+C to stop the server and deactivate" -ForegroundColor Yellow

# Wait for the server process
$host.UI.RawUI.KeyAvailable = $true
Do {
    Start-Sleep -Seconds 1
} Until ($host.UI.RawUI.KeyAvailable)

# Deactivate the virtual environment
Write-Host "Stopping mock server..." -ForegroundColor Cyan
& python -c "import os; os._exit(0)" 2>/dev/null
Write-Host "Deactivating virtual environment..." -ForegroundColor Cyan
& Deactivate