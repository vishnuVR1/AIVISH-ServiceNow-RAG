#!/bin/zsh

PROJECT_DIR="$HOME/AIVISH"
PYTHON="$PROJECT_DIR/venv/bin/python"

LOG_DIR="$HOME/Library/Logs/AIVISH"
mkdir -p "$LOG_DIR"

OLLAMA_URL="http://127.0.0.1:11434/api/tags"
BACKEND_URL="http://127.0.0.1:8000/health"
UI_URL="http://127.0.0.1:5500"

# Start Ollama if it is not already running
if ! curl -fsS --max-time 2 "$OLLAMA_URL" >/dev/null 2>&1; then
  nohup ollama serve >"$LOG_DIR/ollama.log" 2>&1 &

  for i in {1..30}; do
    sleep 1
    if curl -fsS --max-time 2 "$OLLAMA_URL" >/dev/null 2>&1; then
      break
    fi
  done
fi

# Start the Python backend if it is not already running
if ! curl -fsS --max-time 2 "$BACKEND_URL" >/dev/null 2>&1; then
  cd "$PROJECT_DIR" || exit 1

  nohup "$PYTHON" -m uvicorn main:app \
    --host 127.0.0.1 \
    --port 8000 \
    >"$LOG_DIR/backend.log" 2>&1 &

  for i in {1..60}; do
    sleep 1
    if curl -fsS --max-time 2 "$BACKEND_URL" >/dev/null 2>&1; then
      break
    fi
  done
fi

# Start the frontend UI if it is not already running
if ! curl -fsS --max-time 2 "$UI_URL" >/dev/null 2>&1; then
  cd "$PROJECT_DIR" || exit 1

  nohup "$PYTHON" -m http.server 5500 \
    --bind 127.0.0.1 \
    --directory "$PROJECT_DIR" \
    >"$LOG_DIR/ui.log" 2>&1 &

  sleep 2
fi

# Open AIVISH
open "$UI_URL"

exit 0
