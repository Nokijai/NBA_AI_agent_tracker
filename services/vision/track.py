"""Optional YOLO detector/tracker for short basketball clips.

Requires a *locally present* YOLO COCO checkpoint. It never generates tactical
claims or official NBA player identities. Only frame-level detections.
"""
import argparse
import json
from pathlib import Path

def analyze(input_video, weights, output_json, stride=3, conf=0.28, device="cpu"):
    import cv2
    from ultralytics import YOLO

    video_path, weights_path = Path(input_video), Path(weights)
    if not video_path.is_file():
        raise FileNotFoundError(video_path)
    if not weights_path.is_file():
        raise FileNotFoundError("Model weights must exist locally (no automatic download): " + str(weights_path))
    if stride < 1:
        raise ValueError("stride must be positive")

    model = YOLO(str(weights_path))
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Could not open video: " + str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if fps <= 0 or width <= 0 or height <= 0:
        cap.release()
        raise ValueError("Invalid source video metadata")
    frames = []
    index = 0
    try:
        while True:
            ok, image = cap.read()
            if not ok:
                break
            if index % stride == 0:
                # COCO class 0=person; 32=sports ball. Identity is unknown.
                prediction = model.track(
                    image, persist=True, verbose=False, conf=conf,
                    classes=[0, 32], tracker="bytetrack.yaml", device=device,
                )[0]
                objects = []
                boxes = prediction.boxes
                if boxes is not None:
                    ids = boxes.id.cpu().tolist() if boxes.id is not None else [None] * len(boxes)
                    for bbox, score, cls, track_id in zip(
                        boxes.xyxy.cpu().tolist(), boxes.conf.cpu().tolist(),
                        boxes.cls.cpu().tolist(), ids
                    ):
                        cls = int(cls)
                        objects.append({
                            "kind": "person_candidate" if cls == 0 else "ball_candidate",
                            "track_id": int(track_id) if track_id is not None else None,
                            "bbox_xyxy": [round(float(n), 2) for n in bbox],
                            "confidence": round(float(score), 4),
                            "source": "vision_estimate",
                        })
                frames.append({
                    "frame_index": index,
                    "timestamp_seconds": round(index / fps, 4),
                    "objects": objects,
                })
            index += 1
    finally:
        cap.release()
    result = {
        "schema_version": "1.0",
        "source": "video-derived estimates; no player identity or tactical inference",
        "video": {"fps": fps, "width": width, "height": height, "frames": index},
        "sample_stride_frames": stride,
        "sampled_frames": frames,
    }
    target = Path(output_json)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result

def main():
    p = argparse.ArgumentParser(description="Detect/track persons and ball candidates")
    p.add_argument("--video", required=True)
    p.add_argument("--weights", required=True, help="Local YOLO .pt checkpoint")
    p.add_argument("--output", required=True, help="JSON detections destination")
    p.add_argument("--stride", type=int, default=3)
    p.add_argument("--confidence", type=float, default=0.28)
    p.add_argument("--device", default="cpu")
    args = p.parse_args()
    result = analyze(args.video, args.weights, args.output, args.stride, args.confidence, args.device)
    print(f"Tracked {len(result['sampled_frames'])} sampled frames -> {args.output}")

if __name__ == "__main__":
    main()
