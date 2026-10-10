# Vision pipeline, stages 1-5 (`services/worker/`)

PLAN.md stages 1-5 run as one container Lambda driven by Step Functions
(`team36-courtvision-pipeline`). They also run locally with the same code:

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r services/worker/requirements.txt
bash services/worker/export_model.sh                      # once: YOLOv8s -> models/yolov8s.onnx
.venv/bin/python -m services.worker.pipeline --video clip.mp4 --run-dir outputs/run1 --to track
# write outputs/run1/court_points.json (UI click tool, or by hand) and optional roster.json, then:
AWS_PROFILE=nba .venv/bin/python -m services.worker.pipeline --run-dir outputs/run1 --from court
.venv/bin/python -m services.worker.debug_render outputs/run1   # review video: outputs/run1/debug.mp4
```

| Stage | Module | Output | Notes |
| --- | --- | --- | --- |
| 1 Normalize | `normalize.py` | `normalized.mp4`, `meta.json` | constant 30 fps, source resolution kept (OCR needs pixels) |
| 2 Cuts | `segments.py` | `segments.json` | HSV-histogram cuts; one-frame camera flashes ignored |
| 3 Track | `track.py` | `tracks.json`, `camera_motion.json` | YOLOv8s ONNX, IoU+Hungarian tracker, camera-motion compensation, jersey-colour gate |
| 5 Court | `court.py` | `homography.json`, `court_positions.json` | homography from >=4 clicked landmarks per segment, carried to every frame by SIFT keyframe matching |
| 4 Identity | `identify.py` | `identities.json` | Rekognition DetectText + Qwen3-VL per crop, split tracks on number switches, stitch fragments, roster-constrained votes |

Court mapping runs before identity because team clustering needs fans and
bench filtered out first (on-court test: feet inside the lines and a box at
least 0.55 of a standing person's height at that floor point).

Measured on the two training clips (2026-10-10): camera-motion drift between
two clicked anchors 0.3-0.8 ft mean; in 8 hand-scored frames (~72 player
instances) ~57% had the right team and number before tracklet stitching, ~31%
the right team without a number, ~6% a wrong team/role (always on overlapping
players), ~7% not detected; no wrong jersey number was seen. Stitching raised
the share of player frames carrying a number to 83-86%. Lambda arm64 runtime
for a 22 s clip is about 4-5 minutes, mostly tracking.

Everything is an estimate (`confirmed: false`); names come only from the
roster supplied from official data, never from OCR.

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
