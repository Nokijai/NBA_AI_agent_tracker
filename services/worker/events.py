"""Stage 6: event timeline.

- Scorebug OCR (Rekognition DetectText, 1 fps): period, game clock, shot clock, scores. Gives the
  video-time <-> game-clock mapping (used to join official play-by-play) and made baskets.
- Ball holder: YOLO ball boxes matched to the nearest identified player.
- Tactical events: Claude Sonnet 4.6 on frame sheets where identified players are labelled, so it
  names actors by team + number instead of guessing. Every event carries source + confidence.
"""
import hashlib
import json
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from services.worker.segments import iter_frames

OCR_EVERY_S = 1.0
SHEET_FPS, SHEET_COLS, SHEET_ROWS = 2, 3, 2
EVENT_MODEL = os.environ.get("EVENT_MODEL_ID", "global.anthropic.claude-sonnet-4-6")
EVENT_TYPES = ["pass", "drive", "screen", "cut", "shot", "rebound", "turnover", "foul", "dribble_handoff", "post_up"]
CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$|^(\d{1,2})\.(\d)$")
PERIOD = re.compile(r"^(1ST|2ND|3RD|4TH|OT\d?)$", re.I)


def parse_scorebug(lines: list[dict]) -> dict:
    """Rekognition LINE detections -> {period, clock_s, shot_clock, scores[]}.

    "4.5"-style values are the shot clock when an m:ss game clock is also shown, otherwise the
    game clock in the final minute. Logo scorebugs (no team text) take the two largest numbers.
    """
    out = {"period": None, "clock_s": None, "shot_clock": None, "scores": []}
    numbers, decimals = [], []
    box = lambda d: d.get("Geometry", {}).get("BoundingBox", {})
    clocks = [d for d in lines if d["Confidence"] >= 80 and CLOCK.match(d["DetectedText"].strip().replace(" ", ""))]
    if clocks and all(box(d) for d in clocks):
        # The scorebug clock is the lowest one on screen (arena towers above the rim show one too);
        # only text near it counts, so jersey numbers on court are never read as scores.
        anchor = box(max(clocks, key=lambda d: box(d)["Top"]))
        lines = [d for d in lines if abs(box(d).get("Top", 0) - anchor["Top"]) < 0.12
                 and abs(box(d).get("Left", 0) - anchor["Left"]) < 0.35]
    for d in lines:
        text = d["DetectedText"].strip().upper().replace(" ", "")
        if d["Confidence"] < 80:
            continue
        m = CLOCK.match(text)
        if m and m[1] and out["clock_s"] is None:  # noqa: SIM114
            out["clock_s"] = int(m[1]) * 60 + int(m[2])
        elif m and m[3]:
            decimals.append(float(f"{m[3]}.{m[4]}"))
        elif PERIOD.match(text):
            out["period"] = text
        elif team_score := re.fullmatch(r"([A-Z]{2,4})(\d{1,3})", text):
            out["scores"].append({"team": team_score[1], "score": int(team_score[2])})
        elif re.fullmatch(r"\d{1,3}", text):
            box = d.get("Geometry", {}).get("BoundingBox", {})
            numbers.append((int(text), box.get("Top", 0), box.get("Left", 0)))
    if out["clock_s"] is None and decimals:
        out["clock_s"] = decimals.pop(0)
    if not out["scores"]:  # keep screen order (top-to-bottom, left-to-right) so slots stay stable
        big = sorted((n for n in numbers if n[0] > 24), reverse=True)[:2]
        out["scores"] = [{"team": None, "score": n[0]} for n in sorted(big, key=lambda n: (round(n[1], 2), n[2]))]
        numbers = [n for n in numbers if n not in big]
    shot = [n[0] for n in numbers if 0 <= n[0] <= 24] + decimals
    out["shot_clock"] = shot[0] if shot else None
    return out


def clock_samples(scorebugs: list[dict]) -> list[tuple[float, float]]:
    """(video_t, game_clock_s) samples, dropping OCR outliers that break the countdown."""
    pts = [(s["t"], s["clock_s"]) for s in scorebugs if s.get("clock_s") is not None]
    good = []
    for t, c in pts:
        # On a running or stopped clock, clock + t never jumps by more than a few seconds.
        neigh = [c2 + t2 for t2, c2 in pts if abs(t2 - t) <= 4]
        if abs((c + t) - np.median(neigh)) <= 2.5:
            good.append((t, c))
    return good


def video_time_for_clock(samples: list[tuple[float, float]], clock_s: float) -> float | None:
    """First video time at which the game clock reads clock_s (linear between OCR samples)."""
    for (t0, c0), (t1, c1) in zip(samples, samples[1:]):
        if c0 >= clock_s >= c1 and c0 != c1:
            return round(t0 + (c0 - clock_s) / (c0 - c1) * (t1 - t0), 2)
    if samples and abs(samples[0][1] - clock_s) < 0.6:
        return samples[0][0]
    return None


def score_changes(scorebugs: list[dict]) -> list[dict]:
    """Made baskets / free throws from score increases between consecutive scorebug reads."""
    events, prev = [], None
    for s in scorebugs:
        if len(s["scores"]) != 2:
            continue
        cur = [x["score"] for x in s["scores"]]
        if prev and cur != prev["cur"]:
            for i, (a, b) in enumerate(zip(prev["cur"], cur)):
                if 0 < b - a <= 4:
                    events.append({"t": s["t"], "type": "score_change", "points": b - a,
                                   "team": s["scores"][i]["team"], "slot": i, "source": "official_scorebug_ocr",
                                   "confidence": 0.95, "detected_after_s": round(s["t"] - prev["t"], 1)})
        prev = {"t": s["t"], "cur": cur}
    return events


def ball_holders(tracks: list[dict], balls: list[dict], identities: dict) -> list[dict]:
    """Per ball detection: the identified player whose box (padded) contains the ball."""
    boxes = {}
    for t in tracks:
        if identities.get(str(t["track_id"]), {}).get("role") == "player":
            for fr in t["frames"]:
                boxes.setdefault(fr["f"], []).append((t["track_id"], fr["bbox"]))
    out = []
    for b in balls:
        bx = (b["bbox"][0] + b["bbox"][2]) / 2
        by = (b["bbox"][1] + b["bbox"][3]) / 2
        best = None
        for tid, (x1, y1, x2, y2) in boxes.get(b["f"], []):
            pad = 0.35 * (x2 - x1)
            if x1 - pad <= bx <= x2 + pad and y1 <= by <= y2:
                d = abs(bx - (x1 + x2) / 2) + abs(by - (y1 + 0.45 * (y2 - y1)))
                best = min(best or (d, tid), (d, tid))
        if best:
            ident = identities[str(best[1])]
            out.append({"f": b["f"], "track_id": best[1], "team": ident.get("team"), "number": ident.get("number")})
    return out


def label(ident: dict) -> str | None:
    if ident.get("role") != "player" or not ident.get("team"):
        return None
    return f"{ident['team']}#{ident['number']}" if ident.get("number") else f"{ident['team']}?"


def frame_sheets(run_dir: Path, tracks: list[dict], identities: dict, fps: float) -> list[tuple[list[float], bytes]]:
    """2x3 sheets of frames (2 fps) with identified players tagged; returns (times, jpeg)."""
    step = max(1, round(fps / SHEET_FPS))
    by_frame = {}
    for t in tracks:
        tag = label(identities.get(str(t["track_id"]), {}))
        if tag:
            for fr in t["frames"]:
                if fr["f"] % step == 0:
                    by_frame.setdefault(fr["f"], []).append((tag, fr["bbox"]))
    teams = sorted({i["team"] for i in identities.values() if i.get("team")})
    cells, sheets = [], []
    for index, frame in enumerate(iter_frames(run_dir / "normalized.mp4")):
        if index % step:
            continue
        for tag, (x1, y1, x2, y2) in by_frame.get(index, []):
            team = tag.split("#")[0].rstrip("?")
            color = (60, 60, 230) if teams and team == teams[0] else (230, 160, 40)
            cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), color, 2)
            cv2.putText(frame, tag, (int(x1), int(y1) - 8), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 6, cv2.LINE_AA)
            cv2.putText(frame, tag, (int(x1), int(y1) - 8), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        small = cv2.resize(frame, (640, 360))
        t = round(index / fps, 1)
        cv2.rectangle(small, (0, 0), (110, 30), (0, 0, 0), -1)
        cv2.putText(small, f"t={t:.1f}s", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        cells.append((t, small))
        if len(cells) == SHEET_COLS * SHEET_ROWS:
            sheets.append(cells)
            cells = []
    if cells:
        sheets.append(cells)
    out = []
    for cells in sheets:
        blank = np.zeros((360, 640, 3), np.uint8)
        imgs = [c[1] for c in cells] + [blank] * (SHEET_COLS * SHEET_ROWS - len(cells))
        rows = [np.hstack(imgs[r * SHEET_COLS:(r + 1) * SHEET_COLS]) for r in range(SHEET_ROWS)]
        out.append(([c[0] for c in cells], cv2.imencode(".jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()))
    return out


EVENT_PROMPT = """These {n} images are consecutive sheets of frames (2 per second, each labelled t=<seconds>) from
one NBA broadcast possession. Identified players carry tags like HOU#7 (team + jersey number); HOU? means team
known, number unknown. Untagged people may be players the tracker missed.
List the KEY basketball actions you can clearly SEE (at most 12, in time order): the ones that shape the
possession, not every dribble. Allowed types: {types}.
Use only tags that appear in the frames as actors; use null when unsure. Do not use outside knowledge, names,
statistics or game context. Times must be the t= values of the frames where the action happens.
Reply with JSON only: {{"events": [{{"t": <seconds>, "type": "<type>", "actor": "<tag or null>",
"target": "<tag or null>", "description": "<= 15 words", "confidence": <0-1>}}]}}"""


def vlm_events(sheets: list[tuple[list[float], bytes]]) -> list[dict]:
    import boto3
    from botocore.config import Config
    client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-east-1"),
                          config=Config(retries={"max_attempts": 6, "mode": "adaptive"}, read_timeout=180))
    content = [{"image": {"format": "jpeg", "source": {"bytes": jpg}}} for _, jpg in sheets[:20]]
    content.append({"text": EVENT_PROMPT.format(n=len(content), types=", ".join(EVENT_TYPES))})
    reply = client.converse(modelId=EVENT_MODEL, messages=[{"role": "user", "content": content}],
                            inferenceConfig={"maxTokens": 4000, "temperature": 0})
    text = reply["output"]["message"]["content"][0]["text"]
    try:
        events = json.loads(text[text.index("{"):text.rindex("}") + 1])["events"]
    except (ValueError, KeyError):
        return []
    clean = []
    for e in events if isinstance(events, list) else []:
        if isinstance(e, dict) and e.get("type") in EVENT_TYPES and isinstance(e.get("t"), (int, float)):
            clean.append({"t": float(e["t"]), "type": e["type"], "actor": e.get("actor"), "target": e.get("target"),
                          "description": str(e.get("description", ""))[:120], "source": "inferred_vlm",
                          "confidence": float(np.clip(e.get("confidence", 0.5), 0, 1))})
    return clean


def rekognition_lines(jpegs: list[bytes]) -> list[list[dict]]:
    import boto3
    client = boto3.client("rekognition", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    call = lambda b: [d for d in client.detect_text(Image={"Bytes": b})["TextDetections"] if d["Type"] == "LINE"]
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(call, jpegs))


def run(run_dir: Path, ocr=rekognition_lines, vlm=vlm_events) -> dict:
    from services.worker.identify import cached
    meta = json.loads((run_dir / "meta.json").read_text())
    track_doc = json.loads((run_dir / "tracks.json").read_text())
    identities = json.loads((run_dir / "identities.json").read_text())["tracks"]
    fps = meta["fps"]
    step = int(OCR_EVERY_S * fps)
    jpegs, times = [], []
    for index, frame in enumerate(iter_frames(run_dir / "normalized.mp4")):
        if index % step == 0:
            jpegs.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
            times.append(round(index / fps, 2))
    reads = cached(run_dir, "scorebug", ocr, jpegs)
    scorebugs = [{"t": t, **parse_scorebug(lines)} for t, lines in zip(times, reads)]
    samples = clock_samples(scorebugs)
    periods = Counter(s["period"] for s in scorebugs if s["period"])
    teams = Counter(x["team"] for s in scorebugs for x in s["scores"] if x["team"])

    holders = ball_holders(track_doc["tracks"], track_doc.get("ball_candidates", []), identities)
    sheets = frame_sheets(run_dir, track_doc["tracks"], identities, fps)
    events = []
    if vlm and sheets:  # cached by the sheets' content so re-runs don't pay again
        key = hashlib.sha1(b"".join(j for _, j in sheets)).hexdigest()
        cache_path = run_dir / "events_vlm_cache.json"
        cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        if key not in cache:
            cache[key] = vlm(sheets)
            cache_path.write_text(json.dumps(cache))
        events = cache[key]
    # Actors must be tags we actually drew; anything else (a misread number) becomes unknown.
    valid = {label(i) for i in identities.values()} - {None}
    for e in events:
        for key in ("actor", "target"):
            if e.get(key) not in valid:
                e[key] = None
    # Cross-check: a VLM "shot" is corroborated when the scorebug changes within 4 s after it.
    changes = score_changes(scorebugs)
    for e in events:
        if e["type"] == "shot":
            hit = [c for c in changes if 0 <= c["t"] - e["t"] <= 4]
            e["made"] = True if hit else None
            if hit:
                e["confidence"] = round(max(e["confidence"], 0.9), 2)
                e["corroborated_by"] = "scorebug"
    doc = {
        "source": "scorebug: Rekognition DetectText; events: Claude Sonnet 4.6 on labelled frames (inferred)",
        "period": periods.most_common(1)[0][0] if periods else None,
        "scorebug_teams": [t for t, _ in teams.most_common(2)],
        "clock_samples": [{"t": t, "clock_s": c} for t, c in samples],
        "scorebug": scorebugs,
        "score_changes": changes,
        "ball_holders": holders,
        "events": sorted(events, key=lambda e: e["t"]),
    }
    (run_dir / "events.json").write_text(json.dumps(doc, indent=1))
    return doc
