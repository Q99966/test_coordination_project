#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OPS_DIR="$REPO_ROOT/runtime/ops"

stop_process() {
  local name="$1"
  local pid_path="$OPS_DIR/${name}.pid"

  if [[ ! -f "$pid_path" ]]; then
    echo "$name is not running"
    return
  fi

  local pid
  pid="$(cat "$pid_path")"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    echo "Stopped $name (pid $pid)"
  else
    echo "$name pid file existed but process $pid was not running"
  fi
  rm -f "$pid_path"
}

stop_process "supervisor"
stop_process "backend_worker"

echo "WSL stack stopped."
