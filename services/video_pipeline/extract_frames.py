"""Extract actual video frames and write a provenance-preserving manifest.

This is a frame-extraction foundation, NOT a player tracker or tactical analyzer.
Requirements: Python 3.10+, ffmpeg and ffprobe on PATH. No AWS required.
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path


def run(args: list[str]) -> str:
    result = subprocess.run(args, check=True, capture_output=True, text=True)
    return result.stdout


def inspect_video(source: Path) -> dict:
    data = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate:format=duration",
        "-of", "json", str(source),
    ]))
    streams = data.get("streams") or []
    if not streams:
        raise ValueError("No video stream in input.")
    meta = data.get("format") or {}
    return {
        "width": streams[0].get("width"),
        "height": streams[0].get("height"),
        "frame_rate": streams[0].get("r_frame_rate"),
        "duration_seconds": float(meta.get("duration", 0)),
    }


def extract(source: Path, dest: Path, fps: float = 1.0) -> Path:
    if not 0.1 <= fps <= 4.0:
        raise ValueError("sample fps must be between 0.1 and 4")
    if not source.is_file() or source.suffix.lower() not in {".mp4", ".mov", ".mkv"}:
        raise ValueError("Choose an existing MP4/MOV/MKV video.")
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise RuntimeError(f"{tool} is required on PATH")
    meta = inspect_video(source)
    dest.mkdir(parents=True, exist_ok=True)
    frame_dir = dest / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    # Files from an older run must never be mistaken for current input frames.
    for stale in frame_dir.glob("frame_*.jpg"):
        stale.unlink()
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
        "-vf", f"fps={fps},scale=960:-2", "-q:v", "3",
        str(frame_dir / "frame_%05d.jpg"),
    ])
    frames = sorted(frame_dir.glob("frame_*.jpg"))
    manifest = {
        "schema_version": "1.0",
        "source_video": str(source.resolve()),
        "video_metadata": meta,
        "sample_fps": fps,
        "frames": [
            {
                "index": index,
                "timestamp_seconds": round(index / fps, 3),
                "path": str(frame.relative_to(dest)),
                "source": "extracted_video_frame",
            }
            for index, frame in enumerate(frames)
        ],
        "vision_status": "not_analyzed",
        "note": "Frames are real; player IDs, shot quality and tactics are not inferred here.",
    }
    out = dest / "manifest.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, default=1.0)
    args = parser.parse_args()
    print(extract(args.input, args.output_dir, args.fps))
