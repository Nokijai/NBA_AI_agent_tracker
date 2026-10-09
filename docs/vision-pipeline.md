# Baseline automated video tracking (local)

This first vertical slice runs a real vision model on actual frames and
exports a playable MP4 with time-aligned bounding boxes. It is **not yet**
a production AWS worker and does **not** identify specific NBA players,
infer basketball plays, or compute official shot probability or gravity.

Install ffmpeg (H.264/libx264 enabled), Python 3.10+ and CPU/GPU packages:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r services/vision/requirements.txt
bash scripts/process-video.sh input.mp4 /absolute/path/to/already-downloaded-yolo-coco.pt outputs/local
```

The specified model checkpoint must exist locally. The pipeline does not
download a model, use AWS credentials or call an external API. Use only
appropriately licensed weights and lawfully sourced videos.

Output:
- `outputs/local/detections.json`: frame-index/time, candidate boxes,
  model confidence, track ID where available, explicit 'vision_estimate' provenance.
- `outputs/local/annotated.mp4`: H.264 player/ball candidate rectangles.

YOLO's COCO `person` class (0) is **not** an NBA player identity classifier.
COCO `sports ball` class (32) can miss a small/occluded basketball.
Track IDs can change under occlusion or broadcast camera cuts. Never
claim a detected person is a particular named player without independent
official alignment. Next steps are court calibration, temporal event detection,
official NBA metric alignment, and an AgentCore tool consuming validated
events rather than inventing statistics.

For frontend/backend parallel development, start the local mock server with
`bash scripts/local-dev.sh`. The server acknowledges uploads but does not
store the videos or call a vision model. Its UI is a *mock*, distinct from the
CLI video pipeline above.
