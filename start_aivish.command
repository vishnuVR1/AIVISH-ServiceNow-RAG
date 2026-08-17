#!/bin/zsh
set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$PROJECT_DIR/.venv/bin/python"

if [[ ! -x "$PYTHON" ]]; then
  echo "Missing .venv Python at $PYTHON"
  echo "Create it with: python3 -m venv \"$PROJECT_DIR/.venv\""
  exit 1
fi

LOG_DIR="$HOME/Library/Logs/AIVISH"
mkdir -p "$LOG_DIR"

if ! curl -fsS --max-time 2 "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
  nohup ollama serve >"$LOG_DIR/ollama.log" 2>&1 &
fi

if ! curl -fsS --max-time 2 "http://127.0.0.1:8000/health" >/dev/null 2>&1; then
  nohup "$PYTHON" -m uvicorn main:app --host 127.0.0.1 --port 8000 >"$LOG_DIR/backend.log" 2>&1 &
fi

if ! curl -fsS --max-time 2 "http://127.0.0.1:5500/index.html" >/dev/null 2>&1; then
  nohup python3 -m http.server 5500 --bind 127.0.0.1 --directory "$PROJECT_DIR" >"$LOG_DIR/ui.log" 2>&1 &
fi

sleep 2
open "http://127.0.0.1:5500/index.html"
