#!/bin/bash

# BP Agent Studio Startup Script
# Usage: ./start.sh [up|down|reload]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$SCRIPT_DIR/logs"
BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"
PID_FILE="$LOG_DIR/.pids"

# Ports (must match vite.config.ts and backend settings)
BACKEND_PORT=8001
FRONTEND_PORT=5174

# Neo4j Docker configuration
NEO4J_CONTAINER="bp-platform-neo4j"
NEO4J_IMAGE="neo4j:5"
NEO4J_BOLT_PORT=7689
NEO4J_HTTP_PORT=7476
NEO4J_PASSWORD="BPplatform2024"
NEO4J_VOLUME="bp-platform-neo4j-data"

# Create logs directory
mkdir -p "$LOG_DIR"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

print_status() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# ─── Neo4j Functions ───

# Check if Neo4j container is running
neo4j_is_running() {
    docker ps --filter "name=$NEO4J_CONTAINER" --format "{{.Names}}" 2>/dev/null | grep -q "$NEO4J_CONTAINER"
}

# Check if Neo4j container exists (running or stopped)
neo4j_exists() {
    docker ps -a --filter "name=$NEO4J_CONTAINER" --format "{{.Names}}" 2>/dev/null | grep -q "$NEO4J_CONTAINER"
}

# Wait for Neo4j to accept bolt connections
wait_for_neo4j() {
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if docker exec "$NEO4J_CONTAINER" neo4j status 2>/dev/null | grep -q "running"; then
            # Also check bolt port is reachable from host
            if nc -z localhost $NEO4J_BOLT_PORT 2>/dev/null; then
                return 0
            fi
        fi
        attempt=$((attempt + 1))
        sleep 1
    done
    return 1
}

# Start or create the Neo4j container
start_neo4j() {
    if neo4j_is_running; then
        print_status "Neo4j already running ($NEO4J_CONTAINER)"
        return 0
    fi

    if neo4j_exists; then
        # Container exists but is stopped — check if ports are mapped
        local ports=$(docker inspect "$NEO4J_CONTAINER" --format '{{range $p, $conf := .HostConfig.PortBindings}}{{$p}} {{end}}' 2>/dev/null)
        if echo "$ports" | grep -q "7687/tcp"; then
            print_status "Starting existing Neo4j container..."
            docker start "$NEO4J_CONTAINER" > /dev/null 2>&1
        else
            # Container lost port bindings (e.g. after crash) — recreate
            print_warning "Neo4j container has no port bindings, recreating..."
            docker rm "$NEO4J_CONTAINER" > /dev/null 2>&1
            create_neo4j_container
        fi
    else
        print_status "Creating Neo4j container..."
        create_neo4j_container
    fi

    print_status "Waiting for Neo4j to be ready..."
    if wait_for_neo4j; then
        print_status "Neo4j ready (bolt://localhost:$NEO4J_BOLT_PORT)"
    else
        print_error "Neo4j did not become ready in time — check 'docker logs $NEO4J_CONTAINER'"
        return 1
    fi
}

# Create a fresh Neo4j container
create_neo4j_container() {
    docker run -d \
        --name "$NEO4J_CONTAINER" \
        -p "${NEO4J_BOLT_PORT}:7687" \
        -p "${NEO4J_HTTP_PORT}:7474" \
        -e "NEO4J_AUTH=neo4j/${NEO4J_PASSWORD}" \
        -e 'NEO4J_PLUGINS=["apoc"]' \
        -v "${NEO4J_VOLUME}:/data" \
        "$NEO4J_IMAGE" > /dev/null 2>&1
}

# Stop the Neo4j container (does not remove data)
stop_neo4j() {
    if neo4j_is_running; then
        docker stop "$NEO4J_CONTAINER" > /dev/null 2>&1
        print_status "Neo4j stopped"
    fi
}

# ─── Port / Process Functions ───

# Function to kill process on a specific port
kill_port() {
    local port=$1
    local pids=$(lsof -t -i:$port 2>/dev/null)
    if [ -n "$pids" ]; then
        echo "$pids" | xargs kill -9 2>/dev/null
        print_status "Killed process(es) on port $port"
        return 0
    fi
    return 1
}

# Function to stop services
stop_services() {
    print_status "Stopping BP Agent Studio services..."

    # Kill by PID file if exists
    if [ -f "$PID_FILE" ]; then
        while read -r pid; do
            if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
                kill -TERM "$pid" 2>/dev/null
                sleep 0.5
                # Force kill if still alive
                kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
                print_status "Stopped process $pid"
            fi
        done < "$PID_FILE"
        rm -f "$PID_FILE"
    fi

    # Kill any process on our ports (try multiple common frontend ports)
    kill_port $BACKEND_PORT
    kill_port $FRONTEND_PORT
    kill_port 5173
    kill_port 5175
    kill_port 5176

    # Kill by process name patterns (SIGKILL to be sure)
    pkill -9 -f "uvicorn.*app.main" 2>/dev/null
    pkill -9 -f "node.*vite" 2>/dev/null
    pkill -9 -f "esbuild" 2>/dev/null

    # Stop Neo4j container
    stop_neo4j

    # Give processes time to terminate
    sleep 2
    print_status "All services stopped"
}

# Function to start backend
start_backend() {
    print_status "Starting backend..."
    cd "$SCRIPT_DIR/backend"

    # Prefer a Python 3.10+ interpreter; the repo does not support the older
    # 3.9 virtualenv that was already present in this workspace.
    PYTHON_BIN=""
    if command -v python3.11 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3.11)"
    elif command -v python3.10 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3.10)"
    else
        PYTHON_BIN="$(command -v python3)"
    fi

    # Create venv if not exists
    if [ ! -d "venv" ] || ! ./venv/bin/python - <<'PY'
import sys
raise SystemExit(0 if sys.version_info >= (3, 10) else 1)
PY
    then
        print_status "Creating virtual environment with $PYTHON_BIN..."
        rm -rf venv
        "$PYTHON_BIN" -m venv venv
    fi

    source venv/bin/activate

    # Install dependencies and fail fast if the environment is incomplete.
    if ! python -m pip install -r requirements.txt; then
        print_error "Backend dependency installation failed"
        return 1
    fi

    # Copy .env if not exists
    if [ ! -f ".env" ]; then
        cp .env.example .env
        print_warning "Created .env file - please configure your API keys and Neo4j credentials"
    fi

    # Start uvicorn with logs going to file (overwrite)
    python -m uvicorn app.main:app --host 0.0.0.0 --port $BACKEND_PORT > "$BACKEND_LOG" 2>&1 &
    BACKEND_PID=$!
    echo "$BACKEND_PID" >> "$PID_FILE"

    cd "$SCRIPT_DIR"
    print_status "Backend started (PID: $BACKEND_PID)"
}

# Function to start frontend
start_frontend() {
    print_status "Starting frontend..."
    cd "$SCRIPT_DIR/frontend"

    # Load nvm to ensure correct Node.js version
    export NVM_DIR="$HOME/.nvm"
    [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"

    # Install dependencies if needed
    if [ ! -d "node_modules" ]; then
        print_status "Installing npm dependencies..."
        npm install --silent
    fi

    # Start vite with logs going to file (overwrite)
    # Redirect stdin from /dev/null to prevent EIO crash when running in background
    npm run dev < /dev/null > "$FRONTEND_LOG" 2>&1 &
    FRONTEND_PID=$!
    echo "$FRONTEND_PID" >> "$PID_FILE"

    cd "$SCRIPT_DIR"
    print_status "Frontend started (PID: $FRONTEND_PID)"
}

# Function to detect frontend port from log
get_frontend_port() {
    local port=""
    # Wait for Vite to output its URL (up to 10 seconds)
    for i in {1..20}; do
        if [ -f "$FRONTEND_LOG" ]; then
            port=$(grep -oP 'http://localhost:\K[0-9]+' "$FRONTEND_LOG" 2>/dev/null | head -1)
            if [ -n "$port" ]; then
                echo "$port"
                return 0
            fi
        fi
        sleep 0.5
    done
    echo "$FRONTEND_PORT"  # Fallback to configured port
}

# Function to start all services
start_services() {
    print_status "Starting BP Agent Studio..."

    # Clear PID file
    > "$PID_FILE"

    # Start Neo4j first — backend needs it on startup
    start_neo4j || { print_error "Aborting — Neo4j failed to start"; return 1; }
    # Extra pause to ensure Neo4j is fully accepting bolt connections
    sleep 2

    start_backend
    sleep 2
    start_frontend
    sleep 3

    # Detect actual frontend port
    ACTUAL_FRONTEND_PORT=$(get_frontend_port)

    echo ""
    echo "==================================="
    echo -e "${GREEN}BP Agent Studio is running!${NC}"
    echo "==================================="
    echo ""
    echo "Frontend: http://localhost:$ACTUAL_FRONTEND_PORT"
    echo "Backend:  http://localhost:$BACKEND_PORT"
    echo "Neo4j:    http://localhost:$NEO4J_HTTP_PORT (bolt://localhost:$NEO4J_BOLT_PORT)"
    echo "API Docs: http://localhost:$BACKEND_PORT/docs"
    echo ""
    if [ "$ACTUAL_FRONTEND_PORT" != "$FRONTEND_PORT" ]; then
        echo -e "${YELLOW}NOTE: Frontend started on port $ACTUAL_FRONTEND_PORT (configured: $FRONTEND_PORT)${NC}"
        echo -e "${YELLOW}      Run './start.sh down' first to free the port.${NC}"
        echo ""
    fi
    echo "Logs:"
    echo "  Backend:  $BACKEND_LOG"
    echo "  Frontend: $FRONTEND_LOG"
    echo ""
    echo "Use './start.sh down' to stop services"
    echo "Use './start.sh reload' to restart services"
}

# Function to show status
show_status() {
    echo ""
    echo "=== BP Agent Studio Status ==="
    echo ""

    # Check Neo4j
    if neo4j_is_running; then
        echo -e "Neo4j:    ${GREEN}Running${NC} (bolt://localhost:$NEO4J_BOLT_PORT, http://localhost:$NEO4J_HTTP_PORT)"
    else
        echo -e "Neo4j:    ${RED}Stopped${NC}"
    fi

    # Check backend by port (get LISTEN process only)
    local backend_info=$(lsof -i:$BACKEND_PORT 2>/dev/null | grep LISTEN | head -1)
    if [ -n "$backend_info" ]; then
        local backend_pid=$(echo "$backend_info" | awk '{print $2}')
        echo -e "Backend:  ${GREEN}Running${NC} (port $BACKEND_PORT, PID $backend_pid)"
    else
        echo -e "Backend:  ${RED}Stopped${NC}"
    fi

    # Check frontend by scanning common ports (get LISTEN process only)
    local frontend_found=false
    for port in $FRONTEND_PORT 5173 5175 5176; do
        local frontend_info=$(lsof -i:$port 2>/dev/null | grep LISTEN | head -1)
        if [ -n "$frontend_info" ]; then
            local frontend_pid=$(echo "$frontend_info" | awk '{print $2}')
            echo -e "Frontend: ${GREEN}Running${NC} (port $port, PID $frontend_pid)"
            frontend_found=true
            break
        fi
    done
    if [ "$frontend_found" = false ]; then
        echo -e "Frontend: ${RED}Stopped${NC}"
    fi
    echo ""
}

# Function to show logs
show_logs() {
    local service=$1
    case $service in
        backend)
            tail -f "$BACKEND_LOG"
            ;;
        frontend)
            tail -f "$FRONTEND_LOG"
            ;;
        neo4j)
            docker logs -f "$NEO4J_CONTAINER" 2>&1
            ;;
        *)
            print_error "Unknown service: $service. Use 'backend', 'frontend', or 'neo4j'"
            ;;
    esac
}

# Main script logic
case "${1:-up}" in
    up|start)
        stop_services 2>/dev/null
        start_services
        ;;
    down|stop)
        stop_services
        ;;
    reload|restart)
        stop_services
        sleep 1
        start_services
        ;;
    status)
        show_status
        ;;
    logs)
        show_logs "${2:-backend}"
        ;;
    *)
        echo "BP Agent Studio Management Script"
        echo ""
        echo "Usage: $0 [command]"
        echo ""
        echo "Commands:"
        echo "  up, start     Start all services (Neo4j + backend + frontend)"
        echo "  down, stop    Stop all services"
        echo "  reload        Restart all services"
        echo "  status        Show service status"
        echo "  logs [service] Tail logs (backend|frontend|neo4j)"
        echo ""
        exit 1
        ;;
esac
