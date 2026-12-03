#!/usr/bin/env bash
# Round 2 measurements on synth-v2 (30 base pages). Runs are sequential and grouped
# so the VLM on :8090 is switched as few times as possible (one model at a time).
#
#   REREAD_MODE=verify CROP_MIN_H=48 scripts/round2.sh 2>&1 | tee data/round2.log
#   Resume after an interruption (VLM answers are cached per line):
#   SKIP_A=1 REREAD_MODE=verify CROP_MIN_H=48 scripts/round2.sh 2>&1 | tee -a data/round2.log
set -euo pipefail
cd "$(dirname "$0")/.."

DS=synth-v2
MODE="${REREAD_MODE:-verify}"
MINH="${CROP_MIN_H:-0}"
TAU="${TAU:-0.97}"   # rereads cover every line below TAU -> tau curve exact for tau <= TAU
SUB='{"kind":["clean","mixed","stamp"]}'
HY=(--ocr rapid --tau "$TAU" --scope routed --reread-mode "$MODE" --crop-min-height "$MINH")

run() {
  echo "=== $(date '+%H:%M:%S') $*"
  uv run python -m ocr_worker.cli run --dataset "$DS" "$@" 2>&1 \
    | grep -E "^run |overall|vs OCR|peak RSS|Error|Traceback" || true
}

# --- OCR only, all pages (no VLM). SKIP_A=1 skips these when resuming.
if [[ "${SKIP_A:-0}" != 1 ]]; then
  run --method A --ocr rapid
  run --method A --ocr vision
  run --method A --ocr paddle
fi

# --- Qwen3-VL. SKIP_QWEN=1 skips these when resuming.
if [[ "${SKIP_QWEN:-0}" != 1 ]]; then
  run --method C --vlm qwen3-vl-8b --dispute prefer_vlm "${HY[@]}" --filter "$SUB"
  run --method C --vlm qwen3-vl-8b --dispute human "${HY[@]}" --filter "$SUB"   # same rereads (cache)
  run --method B --vlm qwen3-vl-8b --filter "$SUB"
fi

# --- Gemma-4 (C), then D reuses Qwen + Gemma rereads from the cache
run --method C --vlm gemma-4-12b --dispute prefer_vlm "${HY[@]}" --filter "$SUB"
run --method D --vlm qwen3-vl-8b,gemma-4-12b "${HY[@]}" --filter "$SUB"

# --- GLM-OCR
run --method C --vlm glm-ocr --dispute prefer_vlm "${HY[@]}" --filter "$SUB"
run --method B --vlm glm-ocr --filter "$SUB"

echo "=== $(date '+%H:%M:%S') round 2 done"
