"""Build frontend/dist/media/overlay.json from pipeline tracks for the in-browser tracking overlay.

Usage: .venv/bin/python frontend/build_overlay.py outputs/exam/tracks.json outputs/exam/normalized.mp4 \
           3:0-50,46:52-122,87:200-296,142:304-368,150:378-444
The last argument is the key player's track segments (track_id:first-last), checked by eye against the jersey,
because the tracker has no identity and switches IDs.
Web video: ffmpeg -i exam-video/double.mp4 -vf fps=30 -c:v libx264 -preset slow -crf 23 -pix_fmt yuv420p \
           -c:a aac -b:a 128k -movflags +faststart frontend/dist/media/double.mp4
"""
import json
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np


def torso_team(img, box):
    """'h' = red Rockets jersey, 'd' = navy Mavericks jersey, None = anything else (refs, bench, crowd)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    patch = img[int(y0 + 0.2 * h):int(y0 + 0.45 * h), int(x0 + 0.25 * w):int(x1 - 0.25 * w)]
    if patch.size == 0:
        return None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(int)
    hue, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    red = np.mean(((hue < 8) | (hue > 170)) & (sat > 120) & (val > 90))
    navy = np.mean((hue > 100) & (hue < 130) & (sat > 70) & (val > 25) & (val < 150))
    dark = np.mean(val < 70)
    if red > 0.25:
        return "h"
    if navy > 0.12 and dark + navy > 0.55:
        return "d"
    return None


def main(tracks_path, video_path, key_spec, out_path="frontend/dist/media/overlay.json"):
    data = json.loads(Path(tracks_path).read_text())
    W, H = data["width"], data["height"]
    by_frame = {}
    for t in data["tracks"]:
        for f in t["frames"]:
            by_frame.setdefault(f["f"], []).append((t["track_id"], f["bbox"]))

    # Vote each track's team on every 5th frame.
    votes = {}
    cap = cv2.VideoCapture(video_path)
    n = 0
    while True:
        ok, img = cap.read()
        if not ok:
            break
        if n % 5 == 0:
            for tid, box in by_frame.get(n, []):
                votes.setdefault(tid, Counter())[torso_team(img, box)] += 1
        n += 1

    team = {}
    for t in data["tracks"]:
        v = votes.get(t["track_id"], Counter())
        label, count = (v.most_common(1) or [(None, 0)])[0]
        heights = [f["bbox"][3] - f["bbox"][1] for f in t["frames"]]
        bottoms = [f["bbox"][3] for f in t["frames"]]
        if (label and count >= 0.5 * sum(v.values()) and len(t["frames"]) >= 15
                and np.median(heights) > 0.17 * H and np.median(bottoms) < 0.97 * H):
            team[t["track_id"]] = label

    key = [0] * n
    for seg in key_spec.split(","):
        tid, span = seg.split(":")
        first, last = map(int, span.split("-"))
        for f in range(first, last + 1):
            box = next((b for t, b in by_frame.get(f, []) if t == int(tid)), None)
            if box and f < n:
                key[f] = [round(c) for c in box]
    key_ids = {int(seg.split(":")[0]) for seg in key_spec.split(",")}

    frames = [[[tid, *[round(c) for c in box], team[tid]] for tid, box in by_frame.get(f, [])
               if tid in team and not (key[f] and tid in key_ids)] for f in range(n)]
    out = {"fps": data["fps"], "width": W, "height": H,
           "source": data["source"] + "; team from torso colour (video estimate)", "frames": frames, "key": key}
    Path(out_path).write_text(json.dumps(out, separators=(",", ":")))
    print(f"{len(team)} tracks kept ({Counter(team.values())}), {n} frames -> {out_path}")


if __name__ == "__main__":
    main(*sys.argv[1:])
