"""Render provided annotations onto video (CPU/OpenCV). NO basketball inference."""
import argparse
import json
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path


def _safe_text(value: object, limit: int = 110) -> str:
    text = str(value or "").replace("\n", " ").replace("\r", " ").strip()
    return textwrap.shorten(text, width=limit, placeholder="...") if len(text) > limit else text


def active_annotations(analysis: dict, second: float) -> tuple[list[dict], list[str]]:
    """Return only provided evidence active at a timestamp; never invent events."""
    overlays = []
    for item in analysis.get("overlays", [])[:100]:
        try:
            start, end = float(item["start_time"]), float(item["end_time"])
            if 0 <= start <= second < end:
                overlays.append(item)
        except (ValueError, TypeError, KeyError):
            continue
    commentary = []
    for item in analysis.get("commentary", [])[:100]:
        try:
            at = float(item["timestamp_seconds"])
            if 0 <= second - at < 3.5:
                text = _safe_text(item.get("text", ""))
                if text:
                    commentary.append(text)
        except (TypeError, ValueError, KeyError):
            continue
    return overlays[:3], commentary[:2]


def _draw(frame, t: float, analysis: dict, cv2):
    height, width = frame.shape[:2]
    scale = max(0.55, min(width / 1280, 1.25))
    title_h = max(50, int(64 * scale))
    shade = frame.copy()
    cv2.rectangle(shade, (0, 0), (width, title_h), (15, 20, 35), -1)
    frame[:] = cv2.addWeighted(shade, 0.72, frame, 0.28, 0)
    cv2.putText(frame, f"COURTVISION  |  {t:05.1f}s", (18, int(title_h * 0.7)),
                cv2.FONT_HERSHEY_SIMPLEX, scale * 0.85, (255, 255, 255), 2, cv2.LINE_AA)
    if analysis.get("is_demo", False):
        cv2.putText(frame, "DEMO - NOT OFFICIAL ANALYSIS",
                    (int(width * 0.45), int(title_h * 0.7)),
                    cv2.FONT_HERSHEY_SIMPLEX, scale * 0.52, (0, 175, 255), 2, cv2.LINE_AA)

    overlays, narration = active_annotations(analysis, t)
    for idx, item in enumerate(overlays):
        label = _safe_text(item.get("label", "annotation"), 56)
        bbox = item.get("bounding_box")
        if isinstance(bbox, list) and len(bbox) == 4:
            try:
                x, y, w, h = [float(v) for v in bbox]
                if all(0 <= v <= 1 for v in (x, y, w, h)) and x + w <= 1 and y + h <= 1:
                    p1 = (int(x * width), int(y * height))
                    p2 = (int((x + w) * width), int((y + h) * height))
                    cv2.rectangle(frame, p1, p2, (0, 210, 250), max(2, int(scale * 3)))
                    cv2.putText(frame, label, (p1[0], max(title_h + 24, p1[1] - 7)),
                                cv2.FONT_HERSHEY_SIMPLEX, scale * 0.65, (0, 210, 250), 2, cv2.LINE_AA)
                    continue
            except (TypeError, ValueError):
                pass
        cv2.putText(frame, label, (18, title_h + 36 + idx * int(37 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, scale * 0.72, (0, 210, 250), 2, cv2.LINE_AA)
    if narration:
        panel_h = max(82, int((len(narration) + 1) * 34 * scale))
        panel_y = title_h + int(120 * scale)
        shade = frame.copy()
        cv2.rectangle(shade, (0, panel_y), (width, min(height, panel_y + panel_h)), (8, 8, 16), -1)
        frame[:] = cv2.addWeighted(shade, 0.75, frame, 0.25, 0)
        for idx, line in enumerate(narration):
            cv2.putText(frame, line[:100], (18, panel_y + 32 + idx * int(34 * scale)),
                        cv2.FONT_HERSHEY_SIMPLEX, scale * 0.68, (255, 255, 255), 2, cv2.LINE_AA)
    return frame


def _render_ffmpeg(video: Path, analysis: dict, output: Path) -> Path:
    """Render text annotations when OpenCV is unavailable; keep the source audio."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("Install OpenCV or ffmpeg to render overlays.")
    with tempfile.TemporaryDirectory(prefix="courtvision-render-") as temp:
        root = Path(temp)
        filters = ["drawbox=x=0:y=0:w=iw:h=62:color=0x0f1423@0.72:t=fill"]
        font = "/System/Library/Fonts/Supplemental/Arial.ttf"
        font_arg = f"fontfile={font}:" if Path(font).is_file() else ""

        def label(value: object, name: str, start: float, end: float, y: str,
                  color: str = "white", size: int = 30, x: int = 20,
                  boxed: bool = False) -> None:
            if not 0 <= start < end:
                return
            path = root / f"{name}.txt"
            path.write_text(_safe_text(value), encoding="utf-8")
            box_args = ":box=1:boxcolor=black@0.6:boxborderw=8" if boxed else ""
            filters.append(
                f"drawtext={font_arg}textfile={path}:fontcolor={color}:fontsize={size}:"
                f"x={x}:y={y}{box_args}:enable='between(t,{start:.3f},{end:.3f})'"
            )

        label("COURTVISION", "brand", 0, 86400, "18", size=30)
        if analysis.get("is_demo", False):
            label("DEMO - NOT OFFICIAL ANALYSIS", "demo", 0, 86400, "20", "yellow", 24,
                  x=350)
        for index, item in enumerate(analysis.get("overlays", [])[:100]):
            try:
                label(item.get("label", "annotation"), f"overlay-{index}",
                      float(item["start_time"]), float(item["end_time"]),
                      str(82 + 43 * (index % 3)), "yellow", 27)
            except (KeyError, TypeError, ValueError):
                continue
        for index, item in enumerate(analysis.get("commentary", [])[:100]):
            try:
                at = float(item["timestamp_seconds"])
                label(item.get("text", ""), f"commentary-{index}", at, at + 3.5,
                      "220", size=27, boxed=True)
            except (KeyError, TypeError, ValueError):
                continue
        encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True,
                                  text=True, check=True).stdout
        if "libx264" in encoders:
            video_args = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
        elif "libopenh264" in encoders:
            video_args = ["-c:v", "libopenh264", "-b:v", "8M"]
        else:
            raise RuntimeError("ffmpeg needs an H.264 encoder to render an MP4.")
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
                   "-vf", ",".join(filters), "-map", "0:v:0", "-map", "0:a?",
                   *video_args, "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-movflags", "+faststart", str(output)]
        subprocess.run(command, check=True)
    return output


def render(video: Path, analysis_json: Path, output: Path) -> Path:
    if not video.is_file() or not analysis_json.is_file():
        raise FileNotFoundError("Video and analysis JSON files are required.")
    if video.resolve() == output.resolve():
        raise ValueError("Output file must differ from input video.")
    analysis = json.loads(analysis_json.read_text(encoding="utf-8"))
    if analysis.get("status") != "completed":
        raise ValueError("Only completed analyses can be rendered.")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        import cv2
    except ImportError:
        return _render_ffmpeg(video, analysis, output)
    silent = output.with_name(output.stem + ".silent.tmp.mp4")
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError("Cannot open input video.")
    fps = capture.get(cv2.CAP_PROP_FPS)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not fps or fps <= 0 or width <= 0 or height <= 0:
        capture.release()
        raise RuntimeError("Invalid FPS or video dimensions.")
    writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    if not writer.isOpened():
        capture.release()
        raise RuntimeError("Cannot create output video.")
    count = 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            writer.write(_draw(frame, count / fps, analysis, cv2))
            count += 1
    finally:
        writer.release()
        capture.release()
    if count == 0:
        silent.unlink(missing_ok=True)
        raise RuntimeError("Input video had no decodable frames.")
    if shutil.which("ffmpeg"):
        try:
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(silent), "-i", str(video),
                "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy",
                "-c:a", "aac", "-shortest", str(output),
            ], check=True, capture_output=True, text=True)
            silent.unlink(missing_ok=True)
            return output
        except subprocess.CalledProcessError:
            print("WARNING: audio mux failed; video-only MP4 saved.")
    silent.replace(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(render(args.input, args.analysis, args.output))
