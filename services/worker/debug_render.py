"""Review render for stages 1-5: team-coloured boxes + numbers, projected court lines, minimap.

python -m services.worker.debug_render outputs/run1 [--frames 0,150,300] (writes debug.mp4 or PNGs)
"""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from services.worker.court import court_lines, draw_court
from services.worker.segments import iter_frames

PALETTE = [(60, 60, 230), (230, 160, 40), (0, 200, 255)]  # BGR per team label order; refs grey
MAP_SCALE = 5  # px per ft


def minimap(players: list[dict], colors: dict[int, tuple]) -> np.ndarray:
    w, h = int(94 * MAP_SCALE) + 20, int(50 * MAP_SCALE) + 20
    img = np.full((h, w, 3), 40, np.uint8)
    to_px = lambda x, y: (int((x + 47) * MAP_SCALE) + 10, int((y + 25) * MAP_SCALE) + 10)
    for line in court_lines():
        cv2.polylines(img, [np.int32([to_px(*p) for p in line])], False, (200, 200, 200), 1, cv2.LINE_AA)
    for p in players:
        if p["track_id"] in colors:
            cv2.circle(img, to_px(p["x"], p["y"]), 5, colors[p["track_id"]], -1, cv2.LINE_AA)
    return img


def run(run_dir: Path, frames: set[int] | None = None) -> Path:
    tracks = json.loads((run_dir / "tracks.json").read_text())["tracks"]
    ident = json.loads((run_dir / "identities.json").read_text())["tracks"]
    homs = json.loads((run_dir / "homography.json").read_text())["frames"]
    positions = {f["f"]: f["players"] for f in json.loads((run_dir / "court_positions.json").read_text())["frames"]}
    teams = sorted({v["team"] for v in ident.values() if v.get("team")})
    color_of = {}
    for tid, v in ident.items():
        if v["role"] == "player":
            color_of[int(tid)] = PALETTE[teams.index(v["team"]) % 3]
        elif v["role"] == "referee":
            color_of[int(tid)] = (170, 170, 170)
    by_frame = {}
    for t in tracks:
        for fr in t["frames"]:
            by_frame.setdefault(fr["f"], []).append((t["track_id"], fr["bbox"]))
    meta = json.loads((run_dir / "meta.json").read_text())
    raw = run_dir / "debug_raw.mp4"
    writer = None if frames else cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"), meta["fps"],
                                                (meta["width"], meta["height"]))
    for index, frame in enumerate(iter_frames(run_dir / "normalized.mp4")):
        if frames and index not in frames:
            continue
        if str(index) in homs:
            draw_court(frame, np.array(homs[str(index)]), (0, 255, 255), 1)
        for tid, (x1, y1, x2, y2) in by_frame.get(index, []):
            if tid not in color_of:
                continue
            v = ident[str(tid)]
            label = "REF" if v["role"] == "referee" else (f"#{v['number']}" if v["number"] else f"?{tid}")
            c = color_of[tid]
            cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), c, 2)
            cv2.putText(frame, label, (int(x1), int(y1) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(frame, label, (int(x1), int(y1) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.7, c, 2, cv2.LINE_AA)
        mm = minimap(positions.get(index, []), color_of)
        frame[10:10 + mm.shape[0], 10:10 + mm.shape[1]] = mm
        cv2.putText(frame, f"f{index}", (20, mm.shape[0] + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        if writer:
            writer.write(frame)
        else:
            cv2.imwrite(str(run_dir / f"debug_{index:04d}.jpg"), frame)
    if not writer:
        return run_dir
    writer.release()
    out = run_dir / "debug.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "23", str(out)], check=True)
    raw.unlink()
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run_dir", type=Path)
    p.add_argument("--frames", help="comma-separated frame indices to write as JPEGs instead of a video")
    a = p.parse_args()
    print(run(a.run_dir, {int(f) for f in a.frames.split(",")} if a.frames else None))
