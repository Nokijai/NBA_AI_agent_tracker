#!/usr/bin/env bash
# Export the YOLOv8s COCO detector to ONNX (fixed 736x1280 input) for onnxruntime on CPU.
# Needs network + ultralytics/torch once on the build machine; the worker image only needs the .onnx.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p models
tmp="$(mktemp -d)"
python3 -m venv "$tmp/venv"
"$tmp/venv/bin/pip" install -q ultralytics
(cd "$tmp" && "$tmp/venv/bin/python" -c "
from ultralytics import YOLO
YOLO('yolov8s.pt').export(format='onnx', imgsz=[736, 1280], opset=17, simplify=False)")
mv "$tmp/yolov8s.onnx" models/yolov8s.onnx
rm -rf "$tmp"
echo "Wrote services/worker/models/yolov8s.onnx"
