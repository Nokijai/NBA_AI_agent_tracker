#!/usr/bin/env bash
# Local run of worker stages 1-5 + debug video. Usage: bash scripts/test-worker.sh [VIDEO] [RUN_DIR] [SEED_DIR]
# SEED_DIR supplies the hand-made court_points.json, roster.json and OCR/VLM caches (valid only for the same clip).
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
video="${1:-test-video/训练_阿门1月4日 .mp4}"; run="${2:-outputs/mytest}"; seed="${3:-outputs/amen}"
source .venv/bin/activate
mkdir -p "$run"
for f in court_points.json roster.json ocr_cache.json rekognition_cache.json vlm_cache.json; do
  [ -f "$run/$f" ] || { [ -f "$seed/$f" ] && cp "$seed/$f" "$run/"; } || true
done
[ -f "$run/tracks.json" ] && from=court || from=normalize   # reuse tracking (95s) if already done
time python -m services.worker.pipeline ${from:+--from "$from"} --video "$video" --run-dir "$run"
python -m services.worker.debug_render "$run"
ls -la "$run"/*.json "$run/debug.mp4"
open "$run/debug.mp4" 2>/dev/null || true
