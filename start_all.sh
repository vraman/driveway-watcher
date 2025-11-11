#!/bin/bash
#
# Driveway Vision - Unified Startup Script
# Starts both API backend and CV backend with proper dependency management
#

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Print colored message
print_msg() {
    echo -e "${2}${1}${NC}"
}

# Get local IP address
get_local_ip() {
    if [[ "$OSTYPE" == "darwin"* ]]; then
        # macOS
        ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "localhost"
    else
        # Linux
        hostname -I | awk '{print $1}' || echo "localhost"
    fi
}

LOCAL_IP=$(get_local_ip)

print_msg "====================================" "$BLUE"
print_msg "   Driveway Vision - Startup" "$BLUE"
print_msg "====================================" "$BLUE"
echo ""

# Load environment variables
if [ -f .env ]; then
    print_msg "✓ Loading environment from .env" "$GREEN"
    export $(cat .env | grep -v '^#' | xargs)
else
    print_msg "⚠ No .env file found - using defaults" "$YELLOW"
fi

# Set GStreamer environment variables for CV backend
export DYLD_LIBRARY_PATH="/opt/homebrew/lib:$DYLD_LIBRARY_PATH"
export GI_TYPELIB_PATH="/opt/homebrew/lib/girepository-1.0:$GI_TYPELIB_PATH"

# Set API URL if not set
export API_BACKEND_URL="${API_BACKEND_URL:-http://localhost:5000}"
export CV_BACKEND_URL="${CV_BACKEND_URL:-http://localhost:8000}"

print_msg "Configuration:" "$BLUE"
echo "  API Backend:  $API_BACKEND_URL"
echo "  CV Backend:   $CV_BACKEND_URL"
echo "  Local IP:     $LOCAL_IP"
echo ""

# Check dependencies
print_msg "Checking dependencies..." "$BLUE"

if ! command -v uv &> /dev/null; then
    print_msg "✗ 'uv' not found. Please install: https://github.com/astral-sh/uv" "$RED"
    exit 1
fi

print_msg "✓ Dependencies OK" "$GREEN"
echo ""

# Create log directory
mkdir -p logs

# Start API Backend
print_msg "Starting API Backend (port 5000)..." "$BLUE"
uv run python api_server.py > logs/api_server.log 2>&1 &
API_PID=$!
echo "  PID: $API_PID"

# Wait for API backend to start
sleep 2

if ! kill -0 $API_PID 2>/dev/null; then
    print_msg "✗ API Backend failed to start. Check logs/api_server.log" "$RED"
    exit 1
fi

print_msg "✓ API Backend started" "$GREEN"
echo ""

# Start CV Backend
print_msg "Starting CV Backend (port 8000)..." "$BLUE"
./start_web.sh > logs/cv_backend.log 2>&1 &
CV_PID=$!
echo "  PID: $CV_PID"

# Wait for CV backend to start
sleep 2

if ! kill -0 $CV_PID 2>/dev/null; then
    print_msg "✗ CV Backend failed to start. Check logs/cv_backend.log" "$RED"
    kill $API_PID 2>/dev/null
    exit 1
fi

print_msg "✓ CV Backend started" "$GREEN"
echo ""

# Save PIDs to file for cleanup
echo "$API_PID" > logs/api_server.pid
echo "$CV_PID" > logs/cv_backend.pid

# Success message
print_msg "====================================" "$GREEN"
print_msg "   All Services Running!" "$GREEN"
print_msg "====================================" "$GREEN"
echo ""
print_msg "Access Points:" "$BLUE"
echo ""
print_msg "  📱 PWA (Mobile/Desktop):" "$YELLOW"
echo "     http://${LOCAL_IP}:5000"
echo "     http://localhost:5000"
echo ""
print_msg "  📊 API Backend:" "$YELLOW"
echo "     http://${LOCAL_IP}:5000/api/status"
echo ""
print_msg "  📹 CV Backend (Video):" "$YELLOW"
echo "     http://${LOCAL_IP}:8000"
echo ""
print_msg "  📁 Logs:" "$YELLOW"
echo "     tail -f logs/api_server.log"
echo "     tail -f logs/cv_backend.log"
echo ""
print_msg "  💾 Database:" "$YELLOW"
echo "     detections.db (SQLite)"
echo ""
print_msg "Press Ctrl+C to stop all services" "$YELLOW"
echo ""

# Cleanup function
cleanup() {
    echo ""
    print_msg "Stopping services..." "$YELLOW"

    # Kill API backend
    if [ -f logs/api_server.pid ]; then
        API_PID=$(cat logs/api_server.pid)
        kill $API_PID 2>/dev/null && print_msg "✓ API Backend stopped" "$GREEN" || true
        rm logs/api_server.pid
    fi

    # Kill CV backend
    if [ -f logs/cv_backend.pid ]; then
        CV_PID=$(cat logs/cv_backend.pid)
        kill $CV_PID 2>/dev/null && print_msg "✓ CV Backend stopped" "$GREEN" || true
        rm logs/cv_backend.pid
    fi

    # Kill any child processes
    pkill -P $$ 2>/dev/null || true

    print_msg "All services stopped" "$GREEN"
    exit 0
}

# Set up trap for cleanup
trap cleanup SIGINT SIGTERM EXIT

# Monitor services
while true; do
    # Check if API backend is still running
    if ! kill -0 $API_PID 2>/dev/null; then
        print_msg "✗ API Backend died unexpectedly" "$RED"
        print_msg "Check logs/api_server.log for details" "$RED"
        cleanup
    fi

    # Check if CV backend is still running
    if ! kill -0 $CV_PID 2>/dev/null; then
        print_msg "✗ CV Backend died unexpectedly" "$RED"
        print_msg "Check logs/cv_backend.log for details" "$RED"
        cleanup
    fi

    sleep 5
done
