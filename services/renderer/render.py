"""Render bounding-box overlays from vision JSON into browser-compatible H.264 MP4."""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

def render(video, detections, output):
    import cv2
    video_path, target = Path(video), Path(output)
    if video_path.resolve() == target.resolve():
        raise ValueError("Refusing to overwrite original video")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is required to export browser-compatible H.264")
    data = json.loads(Path(detections).read_text(encoding="utf-8"))
    metadata = data["video"]
    sample_stride = max(1, int(data.get("sample_stride_frames", 1)))
    frames = {int(f["frame_index"]): f["objects"] for f in data["sampled_frames"]}
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Could not open input video")
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if fps <= 0 or w <= 0 or h <= 0:
        cap.release()
        raise ValueError("Video metadata invalid")
    if (w, h) != (int(metadata["width"]), int(metadata["height"])):
        cap.release()
        raise ValueError("Detection coordinates and video resolution differ")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "raw.mp4"
        writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        if not writer.isOpened():
            cap.release()
            raise RuntimeError("Cannot open video writer")
        frame_idx = 0
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                sample = frame_idx - frame_idx % sample_stride
                objects = frames.get(sample, []) if frame_idx - sample < sample_stride else []
                for obj in objects:
                    x1, y1, x2, y2 = [int(round(float(v))) for v in obj["bbox_xyxy"]]
                    x1, x2 = sorted((max(0,min(w-1,x1)), max(0,min(w-1,x2))))
                    y1, y2 = sorted((max(0,min(h-1,y1)), max(0,min(h-1,y2))))
                    ball = obj["kind"] == "ball_candidate"
                    color = (30, 200, 255) if ball else (80, 240, 120)
                    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
                    ident = obj.get("track_id")
                    label = ("BALL" if ball else "PERSON") + (f" #{ident}" if ident is not None else "")
                    cv2.putText(frame, label, (x1, max(20, y1-7)), cv2.FONT_HERSHEY_SIMPLEX,
                                0.53, color, 2, cv2.LINE_AA)
                # Label model output as estimated rather than official NBA truth.
                cv2.rectangle(frame, (0, 0), (w, min(43,h)), (15, 19, 27), -1)
                cv2.putText(frame, f"COURTVISION | VIDEO ESTIMATE | {frame_idx/fps:.1f}s",
                            (12, min(29,h-5)), cv2.FONT_HERSHEY_SIMPLEX, 0.65,
                            (255,255,255), 2, cv2.LINE_AA)
                writer.write(frame)
                frame_idx += 1
        finally:
            cap.release()
            writer.release()
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(raw), "-i", str(video_path),
            "-map", "0:v:0", "-map", "1:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
            str(target),
        ]
        subprocess.run(cmd, check=True)
    print(f"Rendered {frame_idx} video frames to {target}")
    return str(target)

def main():
    p = argparse.ArgumentParser(description="Overlay computer-vision detections on a video")
    p.add_argument("--video", required=True)
    p.add_argument("--detections", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    render(a.video, a.detections, a.output)

if __name__ == "__main__":
    main()
