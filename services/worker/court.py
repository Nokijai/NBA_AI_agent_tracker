"""Stage 4 (PLAN stage 5): image -> court homography and per-frame player court positions.

Court frame: feet, origin at centre court, x along the length (-47 left .. 47 right of screen),
y across (-25 far sideline .. 25 near/camera sideline).
Input court_points.json: {"anchors": [{"f": 0, "points": [{"name": "lane_ft_R_far", "px": [u, v]}]}]}
(a point may give "court": [x, y] instead of a landmark name).
"""
import json
from pathlib import Path

import cv2
import numpy as np

HALF_L, HALF_W, MARGIN = 47.0, 25.0, 1.0  # seated front row sits ~2 ft past the sideline
ON_COURT_RATIO = 0.6
PERSON_FT = 6.5               # typical standing height; box height is compared with it
MIN_HEIGHT_RATIO = 0.55       # below this the box is not a standing person (seated fan, head only)
MAX_HEIGHT_RATIO = 1.6        # above this the box covers two stacked players: its bottom is not one player's feet


def _landmarks() -> dict:
    marks = {}
    for side, sx in (("L", -1), ("R", 1)):
        marks[f"ft_center_{side}"] = (sx * 28.0, 0.0)
        marks[f"three_top_{side}"] = (sx * 18.0, 0.0)
        marks[f"hoop_{side}"] = (sx * 41.75, 0.0)
        for edge, sy in (("far", -1), ("near", 1)):
            marks[f"corner_{side}_{edge}"] = (sx * 47.0, sy * 25.0)
            marks[f"lane_baseline_{side}_{edge}"] = (sx * 47.0, sy * 8.0)
            marks[f"lane_ft_{side}_{edge}"] = (sx * 28.0, sy * 8.0)
            marks[f"three_corner_baseline_{side}_{edge}"] = (sx * 47.0, sy * 22.0)
            marks[f"three_corner_end_{side}_{edge}"] = (sx * 33.0, sy * 22.0)
    for edge, sy in (("far", -1), ("near", 1)):
        marks[f"halfcourt_{edge}"] = (0.0, sy * 25.0)
        marks[f"center_circle_{edge}"] = (0.0, sy * 6.0)
    return marks


LANDMARKS = _landmarks()


def court_lines() -> list[np.ndarray]:
    """NBA court markings as polylines in court feet (for overlays, minimap and visual checks)."""
    arc = lambda cx, r, a0, a1: np.array([[cx + r * np.cos(a), r * np.sin(a)] for a in np.linspace(a0, a1, 48)])
    lines = [np.array([[-47, -25], [47, -25], [47, 25], [-47, 25], [-47, -25]]),
             np.array([[0, -25], [0, 25]]), arc(0, 6, 0, 2 * np.pi)]
    for sx in (-1, 1):
        lines.append(np.array([[sx * 47, -8], [sx * 28, -8], [sx * 28, 8], [sx * 47, 8]]))
        lines.append(arc(sx * 28, 6, 0, 2 * np.pi))
        a = np.arcsin(22 / 23.75)  # 3pt arc meets the straight corner segments at y = +-22
        three = arc(sx * 41.75, 23.75, -a, a) if sx < 0 else arc(41.75, 23.75, np.pi + a, np.pi - a)
        lines.append(np.vstack([[[sx * 47, -22]], three, [[sx * 47, 22]]]))
    return lines


def draw_court(frame: np.ndarray, H: np.ndarray, color=(0, 255, 255), thickness=2) -> np.ndarray:
    """Draw the court template onto an image, given its image->court homography H."""
    inv = np.linalg.inv(H)
    for line in court_lines():
        dense = np.vstack([np.linspace(a, b, 20) for a, b in zip(line[:-1], line[1:])])
        px = cv2.perspectiveTransform(np.float32(dense)[None], inv)[0]
        cv2.polylines(frame, [np.int32(px)], False, color, thickness, cv2.LINE_AA)
    return frame


def anchor_homography(points: list[dict]) -> tuple[np.ndarray, float]:
    """Image->court homography from >=4 clicked points; returns (H, mean reprojection error ft)."""
    px = np.float32([p["px"] for p in points])
    ft = np.float32([p["court"] if "court" in p else LANDMARKS[p["name"]] for p in points])
    if len(px) < 4:
        raise ValueError("Need at least 4 court points per anchor")
    H, _ = cv2.findHomography(px, ft, cv2.RANSAC if len(px) > 4 else 0, 1.5)
    if H is None:
        raise ValueError("Court points are degenerate (collinear?)")
    err = np.linalg.norm(cv2.perspectiveTransform(px[None], H)[0] - ft, axis=1).mean()
    return H, float(err)


def propagate(anchor_f: int, C: np.ndarray, G: list[np.ndarray], lo: int, hi: int) -> dict[int, np.ndarray]:
    """Carry the anchor's image->court homography to frames lo..hi (inclusive).

    G[t] maps segment-start pixels to frame t, so C_t = C_anchor @ G[anchor] @ inv(G[t]).
    """
    base = C @ G[anchor_f]
    out = {t: base @ np.linalg.inv(G[t]) for t in range(lo, hi + 1)}
    return {t: H / H[2, 2] for t, H in out.items()}


def to_court(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(np.float32(pts).reshape(1, -1, 2), H)[0]


def run(run_dir: Path) -> dict:
    anchors = json.loads((run_dir / "court_points.json").read_text())["anchors"]
    motions = [np.array(m["G"]) for m in json.loads((run_dir / "camera_motion.json").read_text())["frames"]]
    segs = json.loads((run_dir / "segments.json").read_text())["segments"]
    track_doc = json.loads((run_dir / "tracks.json").read_text())
    tracks, img_w, img_h = track_doc["tracks"], track_doc["width"], track_doc["height"]

    per_frame, anchor_report, validation = {}, [], []
    for seg in segs:
        lo, hi = seg["start_frame"], seg["end_frame"]
        seg_anchors = sorted((a for a in anchors if lo <= a["f"] <= hi), key=lambda a: a["f"])
        chains = []
        for a in seg_anchors:
            H, err = anchor_homography(a["points"])
            anchor_report.append({"f": a["f"], "points": len(a["points"]), "fit_error_ft": round(err, 2)})
            chains.append((a, propagate(a["f"], H, motions, lo, hi)))
        # Leave-one-out check: how far off is anchor A's chain at anchor B's frame?
        for a, chain in chains:
            for b, _ in chains:
                if a is b:
                    continue
                px = np.float32([p["px"] for p in b["points"]])
                ft = np.float32([p.get("court") or LANDMARKS[p["name"]] for p in b["points"]])
                drift = np.linalg.norm(to_court(chain[b["f"]], px) - ft, axis=1)
                validation.append({"from_f": a["f"], "to_f": b["f"], "mean_error_ft": round(float(drift.mean()), 2),
                                   "max_error_ft": round(float(drift.max()), 2)})
        for t in range(lo, hi + 1):
            if chains:  # nearest anchor wins: drift grows with distance from the anchor
                a, chain = min(chains, key=lambda c: abs(c[0]["f"] - t))
                per_frame[t] = chain[t]

    positions, track_flags = {}, {}
    for tr in tracks:
        inside = total = 0
        for fr in tr["frames"]:
            H = per_frame.get(fr["f"])
            if H is None:
                continue
            x1, _, x2, y2 = fr["bbox"]
            # A box cut off by the frame edge has no visible feet: its bottom is not a floor point.
            if y2 >= img_h - 3 or x1 <= 2 or x2 >= img_w - 3:
                continue
            cx, cy = to_court(H, [[(x1 + x2) / 2, y2]])[0]
            # Pixels per foot at that floor point (lateral) -> how tall a standing person would be.
            side = cv2.perspectiveTransform(np.float32([[[cx - 0.5, cy], [cx + 0.5, cy]]]), np.linalg.inv(H))[0]
            height_ratio = (fr["bbox"][3] - fr["bbox"][1]) / max(1e-3, PERSON_FT * np.linalg.norm(side[1] - side[0]))
            ok = abs(cx) <= HALF_L + MARGIN and abs(cy) <= HALF_W + MARGIN and MIN_HEIGHT_RATIO <= height_ratio <= MAX_HEIGHT_RATIO
            inside, total = inside + ok, total + 1
            positions.setdefault(fr["f"], []).append(
                {"track_id": tr["track_id"], "x": round(float(cx), 2), "y": round(float(cy), 2), "in_bounds": bool(ok),
                 "height_ratio": round(float(height_ratio), 2)})
        track_flags[tr["track_id"]] = {"on_court": bool(total and inside / total >= ON_COURT_RATIO),
                                       "in_bounds_ratio": round(inside / total, 3) if total else None}

    (run_dir / "homography.json").write_text(json.dumps({
        "convention": "court_ft = H @ image_px", "anchors": anchor_report, "validation": validation,
        "frames": {t: np.round(H, 8).tolist() for t, H in sorted(per_frame.items())}}))
    doc = {"units": "ft", "origin": "centre court", "tracks": track_flags,
           "frames": [{"f": f, "players": p} for f, p in sorted(positions.items())]}
    (run_dir / "court_positions.json").write_text(json.dumps(doc))
    return {"anchors": anchor_report, "validation": validation,
            "on_court_tracks": sum(v["on_court"] for v in track_flags.values())}
