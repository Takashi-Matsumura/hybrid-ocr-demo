#!/usr/bin/env bash
# Real-scan round 1 on tax-slips-v1 (19 pages, no GT yet). Same hybrid settings as round 2,
# so the outputs can be compared GT-free (mask hallucination, agreement) and re-scored once GT exists.
#
#   scripts/real1.sh 2>&1 | tee data/real1.log
set -euo pipefail
cd "$(dirname "$0")/.."

DS="${DS:-tax-slips-v1}"
TAU="${TAU:-0.97}"
HY=(--ocr rapid --tau "$TAU" --scope routed --reread-mode verify --crop-min-height 48)

run() {
  echo "=== $(date '+%H:%M:%S') $*"
  uv run python -m ocr_worker.cli run --dataset "$DS" "$@" 2>&1 \
    | grep -E "^run |peak RSS|Error|Traceback" || true
}

if [[ "${SKIP_A:-0}" != 1 ]]; then
  run --method A --ocr rapid
  run --method A --ocr vision
  run --method A --ocr paddle
fi
run --method C --vlm qwen3-vl-8b --dispute prefer_vlm "${HY[@]}"
run --method B --vlm qwen3-vl-8b
run --method C --vlm gemma-4-12b --dispute prefer_vlm "${HY[@]}"
run --method B --vlm gemma-4-12b
run --method C --vlm glm-ocr --dispute prefer_vlm "${HY[@]}"
run --method B --vlm glm-ocr
echo "=== $(date '+%H:%M:%S') real1 done"
