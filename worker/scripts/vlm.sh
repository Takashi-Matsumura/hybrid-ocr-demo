#!/usr/bin/env bash
# Run exactly one VLM llama-server for this project on 127.0.0.1:${VLM_PORT:-8090}.
# Never touches ports 8080/8081: only the PID recorded in our pidfile is stopped,
# and only after confirming its command line contains our port.
#
#   scripts/vlm.sh start <qwen3-vl-8b|gemma-4-12b|glm-ocr>
#   scripts/vlm.sh switch <model>   (stop + start)
#   scripts/vlm.sh stop | status
set -euo pipefail

PORT="${VLM_PORT:-8090}"
case "$PORT" in 8080|8081) echo "refusing port $PORT (used by another project)" >&2; exit 2;; esac

M="$HOME/.local/share/llama-models"
STATE_DIR="$(cd "$(dirname "$0")/.." && pwd)/.run"
PIDFILE="$STATE_DIR/vlm-$PORT.pid"
MODELFILE="$STATE_DIR/vlm-$PORT.model"
LOG="$STATE_DIR/vlm-$PORT.log"
mkdir -p "$STATE_DIR"
export PATH="$PATH:/usr/sbin:/sbin"
command -v lsof >/dev/null || { echo "lsof not found; refusing to start without the port check" >&2; exit 2; }

model_args() {
  case "$1" in
    qwen3-vl-8b)
      echo "-m $M/qwen3-vl-8b-instruct/Qwen3VL-8B-Instruct-Q4_K_M.gguf --mmproj $M/qwen3-vl-8b-instruct/mmproj-Qwen3VL-8B-Instruct-F16.gguf" ;;
    gemma-4-12b)
      # main gguf lives at the models root (the subdir only holds the mmproj)
      echo "-m $M/gemma-4-12b-it-Q4_K_M.gguf --mmproj $M/gemma-4-12b-it/mmproj-F16.gguf" ;;
    glm-ocr)
      echo "-m $M/glm-ocr/GLM-OCR-f16.gguf --mmproj $M/glm-ocr/mmproj-GLM-OCR-Q8_0.gguf" ;;
    *) echo "unknown model: $1" >&2; return 1 ;;
  esac
}

ours_pid() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid; pid="$(cat "$PIDFILE")"
  ps -o command= -p "$pid" 2>/dev/null | grep -q -- "--port $PORT" || return 1
  echo "$pid"
}

stop() {
  local pid
  if pid="$(ours_pid)"; then
    kill "$pid"
    for _ in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; perl -e 'select(undef,undef,undef,0.2)'; done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
    echo "stopped pid $pid ($(cat "$MODELFILE" 2>/dev/null))"
  fi
  rm -f "$PIDFILE" "$MODELFILE"
}

start() {
  local name="$1" args
  args="$(model_args "$name")"
  if ours_pid >/dev/null; then echo "already running: $(cat "$MODELFILE"); use switch" >&2; exit 1; fi
  if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null; then echo "port $PORT busy (not ours)" >&2; exit 1; fi
  # shellcheck disable=SC2086
  nohup /opt/homebrew/bin/llama-server $args --host 127.0.0.1 --port "$PORT" \
    -ngl 999 -c "${VLM_CTX:-8192}" --parallel 1 --jinja --metrics >"$LOG" 2>&1 &
  echo $! >"$PIDFILE"; echo "$name" >"$MODELFILE"
  for _ in $(seq 1 300); do
    if curl -sf "http://127.0.0.1:$PORT/health" >/dev/null; then echo "ready: $name on :$PORT (pid $(cat "$PIDFILE"))"; return 0; fi
    kill -0 "$(cat "$PIDFILE")" 2>/dev/null || { echo "llama-server exited; see $LOG" >&2; tail -20 "$LOG" >&2; exit 1; }
    perl -e 'select(undef,undef,undef,0.5)'
  done
  echo "timeout waiting for health; see $LOG" >&2; exit 1
}

case "${1:-}" in
  start) start "$2" ;;
  stop) stop ;;
  switch) stop; start "$2" ;;
  status) if pid="$(ours_pid)"; then echo "running: $(cat "$MODELFILE") pid $pid :$PORT"; else echo "not running"; fi ;;
  *) sed -n '2,9p' "$0"; exit 2 ;;
esac
