#!/bin/bash
# Shell script to run picolo-agent locally (without Docker)
# This sets up a virtual environment, installs dependencies, and starts the mock server

BASE_DIR="."
VENV_DIR="$BASE_DIR/venv"

# Create virtual environment if it doesn't exist
if [ ! -d "$VENV_DIR" ]; then
    echo "Creating virtual environment..."
    python3 -m venv "$VENV_DIR"
fi

# Activate virtual environment
source "$VENV_DIR/bin/activate"

# Install dependencies
echo "Installing dependencies..."
pip install -r requirements.txt

# Start the mock server in the background
echo "Starting mock server..."
python3 -m mock_server.main &

# Wait a moment for the server to start
sleep 2

# Display success message
echo "=== picolo-agent development environment ==="
echo "Mock API running at http://localhost:8000"
echo "API docs at http://localhost:8000/docs"
echo "Press Ctrl+C to stop the server and deactivate"

# Wait for interrupt
trap 'echo "Stopping mock server..."; kill %1 2>/dev/null; deactivate' INT
wait
deactivate