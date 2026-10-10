"""Stage 3: person detection + camera-motion-compensated tracking (ByteTrack-style, two-pass IoU).

Outputs tracks.json (per-track boxes), camera_motion.json (frame-to-frame homographies, used
by the court stage) and fills segments[].type. Track ids carry no identity.
"""
import json
import os
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from services.worker.segments import iter_frames

HIGH, LOW, NEW = 0.4, 0.15, 0.5  # det confidence: first pass / second pass / start a track
MAX_LOST = 45                    # frames a lost track may be re-associated (1.5 s)
MIN_HITS = 15                    # drop tracks shorter than 0.5 s (counted after gap filling)
DETECT_EVERY = int(os.environ.get("DETECT_EVERY", "2"))  # detector cost dominates (~1 s/frame on Lambda arm64)
WIDE_MAX_HEIGHT = 0.3            # median person box height / frame height for a wide shot
COLOR_GATE = 60.0                # Lab distance above which a detection cannot continue a track


def torso_color(frame: np.ndarray, bbox) -> np.ndarray:
    """Median Lab colour of the jersey: upper-body centre minus pixels that match the floor.

    The floor beside the player (sampled just left/right of the box at chest height) is removed
    first: on a light wood floor a thin or side-on player's box is mostly floor, which made
    navy jerseys look white.
    """
    h_img, w_img = frame.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in bbox)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w_img, max(x2, x1 + 4)), min(h_img, max(y2, y1 + 4))
    h, w = y2 - y1, x2 - x1
    ty1, ty2 = y1 + int(h * 0.18), y1 + max(int(h * 0.5), int(h * 0.18) + 1)
    lab = lambda img: cv2.cvtColor(img, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    torso = lab(frame[ty1:ty2, x1 + int(w * 0.2):x1 + max(int(w * 0.8), int(w * 0.2) + 1)])
    pad = max(4, w // 4)
    side = [frame[ty1:ty2, max(0, x1 - pad):x1], frame[ty1:ty2, x2:min(w_img, x2 + pad)]]
    side = [lab(sd) for sd in side if sd.size]
    if side:
        floor = np.median(np.vstack(side), axis=0)
        keep = np.linalg.norm(torso - floor, axis=1) > 25
        if keep.sum() >= max(10, 0.15 * len(torso)):
            torso = torso[keep]
    return np.median(torso, axis=0)


def iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Pairwise IoU between (N,4) and (M,4) xyxy arrays."""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area = lambda r: (r[:, 2] - r[:, 0]) * (r[:, 3] - r[:, 1])
    return inter / (area(a)[:, None] + area(b)[None, :] - inter + 1e-9)


def warp_box(box: np.ndarray, H: np.ndarray) -> np.ndarray:
    """Move a box with the camera: warp its bottom-centre and scale its size by the local zoom."""
    w, h = box[2] - box[0], box[3] - box[1]
    pts = cv2.perspectiveTransform(np.float32([[[(box[0] + box[2]) / 2, box[3]], [box[2], box[3]]]]), H)[0]
    s = max(1e-3, (pts[1, 0] - pts[0, 0]) / max(w / 2, 1e-3))
    fx, fy = pts[0]
    return np.array([fx - w * s / 2, fy - h * s, fx + w * s / 2, fy])


class CameraMotion:
    """Camera pan/zoom as a homography from the segment's first frame.

    Each frame is matched to a reference keyframe, not to the previous frame: chaining 400+
    frame-to-frame estimates drifted ~9 ft on the test clips, keyframe matching <1 ft. The
    reference moves forward only when overlap gets low (few inliers). Moving players are left
    to RANSAC: masking detected people (incl. the crowd) removed the stable background and
    raised drift from 0.4 ft to 3.6 ft.
    """
    MIN_INLIERS = 150

    def __init__(self, width: int):
        self.scale = 960 / width
        self.features = cv2.SIFT_create(3000)  # ORB drifted 5 ft on the Flagg clip, SIFT 0.7 ft
        self.matcher = cv2.BFMatcher(cv2.NORM_L2)
        self.ref = self.prev = None  # (keypoints, descriptors, G of that frame)

    def _homography(self, a, b) -> tuple[np.ndarray | None, int]:
        if a[1] is None or b[1] is None:
            return None, 0
        pairs = self.matcher.knnMatch(a[1], b[1], k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
        if len(good) < 20:
            return None, 0
        src = np.float32([a[0][m.queryIdx].pt for m in good])
        dst = np.float32([b[0][m.trainIdx].pt for m in good])
        H, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 1.5)
        if H is None:
            return None, 0
        S = np.diag([self.scale, self.scale, 1.0])
        return np.linalg.inv(S) @ H @ S, int(inliers.sum())

    def __call__(self, frame: np.ndarray, reset: bool) -> tuple[np.ndarray, int]:
        """Returns (G, inliers) where pixel p in the segment's first frame is at G @ p in this frame."""
        s = self.scale
        gray = cv2.cvtColor(cv2.resize(frame, None, fx=s, fy=s), cv2.COLOR_BGR2GRAY)
        kp, des = self.features.detectAndCompute(gray, None)
        if reset or self.ref is None:
            self.ref = self.prev = (kp, des, np.eye(3))
            return np.eye(3), 0
        H, inliers = self._homography(self.ref, (kp, des))
        if H is not None and inliers >= self.MIN_INLIERS:
            G = H @ self.ref[2]
        else:  # low overlap: step from the previous frame and make this frame the new reference
            Hp, inliers = self._homography(self.prev, (kp, des))
            G = (Hp if Hp is not None else np.eye(3)) @ self.prev[2]
            self.ref = (kp, des, G)
        G = G / G[2, 2]
        self.prev = (kp, des, G)
        return G, inliers


class Tracker:
    def __init__(self):
        self.next_id, self.active, self.finished = 1, [], []

    def _match(self, tracks, boxes, labs, threshold):
        if not tracks or len(boxes) == 0:
            return [], list(range(len(tracks))), list(range(len(boxes)))
        overlap = iou(np.array([t["pred"] for t in tracks]), boxes)
        # Jersey-colour gate: a white jersey never continues a navy track (stops cross-team swaps).
        color_gap = np.linalg.norm(np.array([t["lab"] for t in tracks])[:, None] - labs[None], axis=2)
        overlap[color_gap > COLOR_GATE] = 0
        rows, cols = linear_sum_assignment(-overlap)
        pairs = [(r, c) for r, c in zip(rows, cols) if overlap[r, c] >= threshold]
        used_r, used_c = {r for r, _ in pairs}, {c for _, c in pairs}
        return pairs, [r for r in range(len(tracks)) if r not in used_r], [c for c in range(len(boxes)) if c not in used_c]

    def step(self, frame_index: int, dets: list[dict], motion: np.ndarray, reset: bool):
        if reset:  # camera cut: tracks never continue across shots
            self.finished += self.active
            self.active = []
        for t in self.active:
            t["pred"] = warp_box(t["pred"], motion) + t["vel"]
        boxes = np.array([d["bbox"] for d in dets]).reshape(-1, 4)
        conf = np.array([d["conf"] for d in dets])
        labs = np.array([d["lab"] for d in dets]).reshape(-1, 3)
        high, low = np.where(conf >= HIGH)[0], np.where((conf >= LOW) & (conf < HIGH))[0]
        pairs, lost, new = self._match(self.active, boxes[high], labs[high], 0.3)
        matched = [(self.active[r], high[c]) for r, c in pairs]
        rest = [self.active[r] for r in lost]
        pairs2, lost2, _ = self._match(rest, boxes[low], labs[low], 0.5)
        matched += [(rest[r], low[c]) for r, c in pairs2]
        for t, d in matched:
            box = boxes[d]
            t["vel"] = np.clip(t["vel"] + 0.3 * (box - t["pred"]), -25, 25)  # pred already includes vel
            t["pred"], t["lost"] = box.copy(), 0
            t["lab"] = 0.9 * t["lab"] + 0.1 * labs[d]
            t["frames"].append({"f": frame_index, "bbox": [round(v, 1) for v in box.tolist()],
                                "conf": round(float(conf[d]), 3)})
        for r in lost2:
            rest[r]["lost"] += 1
            rest[r]["vel"] *= 0.8
        for c in new:
            if conf[high[c]] >= NEW:
                box = boxes[high[c]]
                self.active.append({"id": self.next_id, "pred": box.copy(), "vel": np.zeros(4), "lost": 0,
                                    "lab": labs[high[c]].copy(),
                                    "frames": [{"f": frame_index, "bbox": [round(v, 1) for v in box.tolist()],
                                                "conf": round(float(conf[high[c]]), 3)}]})
                self.next_id += 1
        self.finished += [t for t in self.active if t["lost"] > MAX_LOST]
        self.active = [t for t in self.active if t["lost"] <= MAX_LOST]

    def tracks(self) -> list[dict]:
        done = sorted(self.finished + self.active, key=lambda t: t["id"])
        out = [{"track_id": t["id"], "frames": fill_gaps(t["frames"], DETECT_EVERY)} for t in done]
        return [t for t in out if len(t["frames"]) >= MIN_HITS]


def fill_gaps(frames: list[dict], max_gap: int) -> list[dict]:
    """Linearly interpolate boxes for frames skipped between detections (gap <= max_gap)."""
    out = []
    for a, b in zip(frames, frames[1:]):
        out.append(a)
        gap = b["f"] - a["f"]
        if 1 < gap <= max_gap:
            for k in range(1, gap):
                w = k / gap
                out.append({"f": a["f"] + k, "conf": min(a["conf"], b["conf"]), "interpolated": True,
                            "bbox": [round((1 - w) * x + w * y, 1) for x, y in zip(a["bbox"], b["bbox"])]})
    return out + frames[-1:]


def run(run_dir: Path, detector=None) -> dict:
    from services.worker.detector import Detector
    detector = detector or Detector()
    meta = json.loads((run_dir / "meta.json").read_text())
    seg_doc = json.loads((run_dir / "segments.json").read_text())
    starts = {s["start_frame"] for s in seg_doc["segments"]}
    camera, tracker = CameraMotion(meta["width"]), Tracker()
    motions, balls, heights, prev_G = [], [], {}, np.eye(3)
    for index, frame in enumerate(iter_frames(run_dir / "normalized.mp4")):
        reset = index in starts and index > 0
        # Detect on every DETECT_EVERY-th frame (and on cuts); camera motion runs on all frames.
        dets = detector(frame) if index % DETECT_EVERY == 0 or reset else []
        people = [d for d in dets if d["cls"] == "person" and d["conf"] >= LOW]
        for d in people:
            d["lab"] = torso_color(frame, d["bbox"])
        G, inliers = camera(frame, reset or index == 0)
        motions.append({"f": index, "G": np.round(G, 8).tolist(), "inliers": inliers})
        step = np.eye(3) if reset or index == 0 else G @ np.linalg.inv(prev_G)
        prev_G = G
        tracker.step(index, people, step, reset)
        balls += [{"f": index, **d} for d in dets if d["cls"] == "ball" and d["conf"] >= 0.3]
        heights.setdefault(index, [d["bbox"][3] - d["bbox"][1] for d in people if d["conf"] >= HIGH])
    tracks = tracker.tracks()
    for seg in seg_doc["segments"]:
        hs = [h for f in range(seg["start_frame"], seg["end_frame"] + 1) for h in heights.get(f, [])]
        seg["type"] = "live_wide" if hs and np.median(hs) / meta["height"] < WIDE_MAX_HEIGHT else "closeup"
    (run_dir / "segments.json").write_text(json.dumps(seg_doc, indent=2))
    (run_dir / "camera_motion.json").write_text(json.dumps(
        {"convention": "p_t = G_t @ p_segment_start", "frames": motions}))
    doc = {"fps": meta["fps"], "width": meta["width"], "height": meta["height"],
           "source": "video-derived estimate (YOLOv8s + IoU tracker); no identity", "tracks": tracks,
           "ball_candidates": balls}
    (run_dir / "tracks.json").write_text(json.dumps(doc))
    (run_dir / "tracks_raw.json").unlink(missing_ok=True)  # identify re-derives splits from this run
    return doc
