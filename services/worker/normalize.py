"""Stage 1: probe the source clip and make a constant-30fps working copy."""
import json
import subprocess
from pathlib import Path

FPS = 30


def probe(video: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate,nb_frames:format=duration", "-of", "json", str(video)],
        check=True, capture_output=True, text=True).stdout
    data = json.loads(out)
    stream, num_den = data["streams"][0], data["streams"][0]["r_frame_rate"].split("/")
    return {
        "width": int(stream["width"]), "height": int(stream["height"]),
        "fps": round(int(num_den[0]) / int(num_den[1]), 3),
        "duration": float(data["format"]["duration"]),
    }


def run(video: Path, run_dir: Path, draw_team: str | None = None) -> dict:
    source = probe(video)
    if source["width"] < 640 or source["duration"] <= 0:
        raise ValueError(f"Unsupported video: {source}")
    target = run_dir / "normalized.mp4"
    # Keep source resolution (capped at 1080p): jersey OCR needs the pixels.
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(video), "-map", "0:v:0", "-map", "0:a:0?",
         "-vf", f"fps={FPS},scale=-2:'min(1080,ih)'", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(target)],
        check=True)
    work = probe(target)
    meta = {"source": source, "fps": FPS, "width": work["width"], "height": work["height"],
            "duration": work["duration"], "frames": round(work["duration"] * FPS), "draw_team": draw_team}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    return meta
