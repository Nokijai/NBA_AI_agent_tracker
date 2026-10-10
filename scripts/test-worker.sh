#!/usr/bin/env bash
# Local run of worker stages 1-5 + debug video. Usage: bash scripts/test-worker.sh VIDEO [RUN_DIR] [SEED_DIR]
# SEED_DIR supplies the hand-made court_points.json, roster.json and OCR/VLM caches (valid only for the same clip).
# Identity may invoke paid Rekognition/Bedrock APIs if matching caches are absent.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [ "$#" -lt 1 ] || [ ! -f "$1" ]; then
  echo "Usage: bash scripts/test-worker.sh VIDEO [RUN_DIR] [SEED_DIR]" >&2
  exit 2
fi
video="$1"; run="${2:-outputs/mytest}"; seed="${3:-outputs/amen}"
if [ -f .venv/bin/activate ]; then
  source .venv/bin/activate
fi
python3 -c 'import boto3, cv2, numpy, scipy, PIL' 2>/dev/null || {
  echo "Worker dependencies missing. Install services/worker/requirements.txt in a virtual environment." >&2
  exit 2
}
mkdir -p "$run"
for f in court_points.json roster.json ocr_cache.json rekognition_cache.json vlm_cache.json; do
  [ -f "$run/$f" ] || { [ -f "$seed/$f" ] && cp "$seed/$f" "$run/"; } || true
done
[ -f "$run/tracks.json" ] && from=court || from=normalize   # reuse tracking (95s) if already done
time python3 -m services.worker.pipeline --from "$from" --to identify --video "$video" --run-dir "$run"
python3 -m services.worker.debug_render "$run"
ls -la "$run"/*.json "$run/debug.mp4"
open "$run/debug.mp4" 2>/dev/null || true
