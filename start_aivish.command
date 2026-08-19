#!/bin/zsh
set -e

# Resolve the project directory from this script's own location. Colleagues
# can clone the repository anywhere without editing a hardcoded home path.
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$PROJECT_DIR/.venv/bin/python"

# Fail early with a helpful message if the colleague has not created the
# project-specific Python environment yet.
if [[ ! -x "$PYTHON" ]]; then
  echo "Missing .venv Python at $PYTHON"
  echo "Create it with: python3 -m venv \"$PROJECT_DIR/.venv\""
  exit 1
fi

LOG_DIR="$HOME/Library/Logs/AIVISH"
mkdir -p "$LOG_DIR"

# Ollama is a separate local service. Start it only when its health endpoint
# is not responding; this avoids launching duplicate Ollama processes.
if ! curl -fsS --max-time 2 "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
  nohup ollama serve >"$LOG_DIR/ollama.log" 2>&1 &
fi

# Start the FastAPI backend with the project's .venv Python. The backend
# provides /health, /query, /sync, and /ingest_docs to the green UI.
if ! curl -fsS --max-time 2 "http://127.0.0.1:8000/health" >/dev/null 2>&1; then
  nohup "$PYTHON" -m uvicorn main:app --host 127.0.0.1 --port 8000 >"$LOG_DIR/backend.log" 2>&1 &
fi

# Serve the original HTML/CSS/JavaScript UI separately from the API. This
# keeps the static files easy to inspect and avoids mixing two UI versions.
if ! curl -fsS --max-time 2 "http://127.0.0.1:5500/index.html" >/dev/null 2>&1; then
  nohup python3 -m http.server 5500 --bind 127.0.0.1 --directory "$PROJECT_DIR" >"$LOG_DIR/ui.log" 2>&1 &
fi

# Give the local services a moment to bind their ports before opening Safari.
sleep 2
open "http://127.0.0.1:5500/index.html"
