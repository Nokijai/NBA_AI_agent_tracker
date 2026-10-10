#!/usr/bin/env bash
# Local CPU/GPU proof-of-pipeline, not a substitute for organizer-hosted AgentCore.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "Usage: bash scripts/process-video.sh INPUT.mp4 EXISTING_YOLO_WEIGHTS.pt [OUTPUT_DIR]" >&2
  exit 2
fi
video="$1"
weights="$2"
dir="${3:-outputs/local}"
mkdir -p "$dir"
python3 services/vision/track.py --video "$video" --weights "$weights" \
  --output "$dir/detections.json" --stride "${VISION_STRIDE:-3}" --device "${VISION_DEVICE:-cpu}"
python3 services/renderer/render.py --video "$video" --detections "$dir/detections.json" \
  --output "$dir/annotated.mp4"
echo "Vision JSON: $dir/detections.json"
echo "Annotated video: $dir/annotated.mp4"
