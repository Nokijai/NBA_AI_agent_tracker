"""Stage 2: camera-cut detection. Segment type (wide/closeup) is filled in by the track stage."""
import json
from pathlib import Path

import cv2
import numpy as np

CUT_DISTANCE = 0.45  # Bhattacharyya distance between consecutive HSV histograms
MIN_SEGMENT_FRAMES = 15


def frame_hist(frame: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(cv2.resize(frame, (320, 180)), cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [32, 16], [0, 180, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def find_cuts(frames, persist: int = 3) -> list[int]:
    """Frame indices that start a new shot (excluding 0).

    A cut must persist (t-1 also differs from t+persist-1) and must not return to the earlier
    scene (t-2 also differs from t), so neither edge of a one-frame camera flash is a cut.
    """
    hists = [frame_hist(f) for f in frames]
    dist = lambda a, b: cv2.compareHist(hists[a], hists[b], cv2.HISTCMP_BHATTACHARYYA)
    cuts, last_cut = [], 0
    for t in range(1, len(hists) - persist + 1):
        if t - last_cut >= MIN_SEGMENT_FRAMES and dist(t - 1, t) > CUT_DISTANCE \
                and dist(t - 1, t + persist - 1) > CUT_DISTANCE and (t < 2 or dist(t - 2, t) > CUT_DISTANCE):
            cuts.append(t)
            last_cut = t
    return cuts


def iter_frames(video: Path):
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {video}")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                return
            yield frame
    finally:
        cap.release()


def build(cuts: list[int], frames: int, fps: float) -> list[dict]:
    bounds = [0, *cuts, frames]
    return [{"index": i, "start_frame": a, "end_frame": b - 1, "start": round(a / fps, 3),
             "end": round(b / fps, 3), "type": None} for i, (a, b) in enumerate(zip(bounds, bounds[1:]))]


def run(run_dir: Path) -> list[dict]:
    meta = json.loads((run_dir / "meta.json").read_text())
    count = [0]

    def counted():
        for frame in iter_frames(run_dir / "normalized.mp4"):
            count[0] += 1
            yield frame

    cuts = find_cuts(counted())
    meta["frames"] = count[0]  # trust decoded count over duration * fps
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    segments = build(cuts, count[0], meta["fps"])
    (run_dir / "segments.json").write_text(json.dumps({"source": "histogram", "segments": segments}, indent=2))
    return segments
