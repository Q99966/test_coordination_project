#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PROJECT_NAME="${PROJECT_NAME:-voice-assistant}"
SUPERVISOR_INTERVAL="${SUPERVISOR_INTERVAL:-10}"
BACKEND_INTERVAL="${BACKEND_INTERVAL:-10}"
PYTHON_BIN="${PYTHON_BIN:-python}"
RUN_HEALTH_CHECK="${RUN_HEALTH_CHECK:-0}"
HEALTH_CHECK_DELAY="${HEALTH_CHECK_DELAY:-2}"
OPS_DIR="$SCRIPT_DIR/runtime/ops"

mkdir -p "$OPS_DIR"

start_loop() {
  local name="$1"
  local interval="$2"
  local command="$3"
  local log_path="$OPS_DIR/${name}.log"
  local pid_path="$OPS_DIR/${name}.pid"

  if [[ -f "$pid_path" ]]; then
    local existing_pid
    existing_pid="$(cat "$pid_path")"
    if kill -0 "$existing_pid" 2>/dev/null; then
      echo "$name already running with pid $existing_pid"
      return
    fi
    rm -f "$pid_path"
  fi

  nohup bash -lc "
    cd '$SCRIPT_DIR'
    while true; do
      echo \"[\$(date '+%Y-%m-%d %H:%M:%S')] starting $name\" >> '$log_path'
      $command >> '$log_path' 2>&1 || true
      sleep '$interval'
    done
  " >/dev/null 2>&1 &

  echo $! > "$pid_path"
  echo "Started $name with pid $(cat "$pid_path")"
  echo "  log: $log_path"
}

start_loop "supervisor" "$SUPERVISOR_INTERVAL" "$PYTHON_BIN supervisor.py"
start_loop "backend_worker" "$BACKEND_INTERVAL" "$PYTHON_BIN worker.py codex-backend"

echo "WSL stack started."

if [[ "$RUN_HEALTH_CHECK" == "1" ]]; then
  sleep "$HEALTH_CHECK_DELAY"
  echo "Running WSL health check..."
  "$PYTHON_BIN" check_stack_health.py --project-name "$PROJECT_NAME" --scope wsl --require-processes
else
  echo "Tip: run health check with:"
  echo "  python check_stack_health.py --project-name $PROJECT_NAME --scope wsl --require-processes"
fi
