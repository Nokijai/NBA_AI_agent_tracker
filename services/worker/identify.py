"""Stage 5 (PLAN stage 4): team by jersey colour, jersey number by OCR voted across each track.

Readings come from Rekognition DetectText and Qwen3-VL on the same crops (about one per second
of track). A track whose readings switch consistently from one number to another is split where
it overlapped another player most: the tracker swapped identities there.

Inputs: tracks.json, court_positions.json (on-court flags), normalized.mp4 and optional roster.json:
  {"teams": [{"abbr": "HOU", "jersey": "light" | "dark" | "#rrggbb",
              "players": [{"player_id": "1630567", "name": "Amen Thompson", "number": "1"}]}]}
Output identities.json. Everything is an estimate with a confidence and confirmed=false until a
human confirms it in the review UI.
"""
import hashlib
import json
import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from services.worker.segments import iter_frames
from services.worker.track import iou, torso_color

COLOR_SAMPLES = 20
OCR_EVERY, OCR_MIN, OCR_MAX = 30, 4, 24  # one OCR crop per second of track, within these bounds
VLM_WEIGHT = 0.8                         # a VLM reading counts like a 80%-confidence OCR word
VLM_MODEL = os.environ.get("VLM_MODEL_ID", "qwen.qwen3-vl-235b-a22b")
VLM_PROMPT = ("The image is a strip of {n} numbered crops (1-{n}, left to right) from a basketball broadcast. "
              "For each crop give: n = the jersey number only if clearly visible, else null (do not guess); "
              "k = who is shown: \"light\" (player in a white/light jersey), \"dark\" (player in a dark jersey), "
              "\"ref\" (referee) or \"other\" (coach, fan, staff, unclear). "
              'Reply with JSON only: {{"crops": [{{"n": <string or null>, "k": <string>}}, ... {n} items]}}')
KINDS = {"light", "dark", "ref", "other"}
MIN_KIND_VOTES = 3  # VLM role/shade votes needed to override colour clustering
MIN_BOX_H = 70          # px; smaller torsos are too blurry for OCR
MIN_NUMBER_SCORE = 0.9  # summed OCR confidence needed to accept a number
DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "i": "1", "S": "5", "Z": "2"})


def weighted_kmeans(x: np.ndarray, w: np.ndarray, k: int, iters: int = 50) -> np.ndarray:
    """Deterministic weighted k-means (farthest-point init); returns labels."""
    centers = [x[np.argmax(w)]]
    for _ in range(1, k):
        d = np.min([np.linalg.norm(x - c, axis=1) for c in centers], axis=0)
        centers.append(x[np.argmax(d * w)])
    centers = np.array(centers)
    for _ in range(iters):
        labels = np.argmin(np.linalg.norm(x[:, None] - centers[None], axis=2), axis=1)
        new = np.array([np.average(x[labels == j], axis=0, weights=w[labels == j]) if (labels == j).any()
                        else centers[j] for j in range(k)])
        if np.allclose(new, centers):
            break
        centers = new
    return labels


def parse_ocr(detections: list[dict]) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """Split Rekognition text into jersey-number and name candidates as (text, confidence 0-1)."""
    numbers, words = [], []
    for d in detections:
        if d.get("Type") != "WORD":
            continue
        raw, conf = d["DetectedText"].strip(), d["Confidence"] / 100
        fixed = raw.translate(DIGIT_FIX)
        if re.fullmatch(r"\d{1,2}", fixed) and (fixed == "0" or not fixed.startswith("0") or fixed == "00"):
            numbers.append((fixed, conf))
        elif re.fullmatch(r"[A-Za-z.'-]{3,}", raw):
            words.append((raw.upper(), conf))
    return numbers, words


def vote(numbers: list[tuple[str, float]], allowed: set[str] | None) -> tuple[str | None, float, dict]:
    tally = defaultdict(float)
    for n, c in numbers:
        if allowed is None or n in allowed:
            tally[n] += c
    if not tally:
        return None, 0.0, {}
    best = max(tally, key=tally.get)
    share = tally[best] / sum(tally.values())
    if tally[best] < MIN_NUMBER_SCORE or share < 0.6:
        return None, round(share, 2), dict(tally)
    return best, round(share, 2), {k: round(v, 2) for k, v in tally.items()}


def ocr_crop(frame: np.ndarray, bbox: list[float]) -> np.ndarray:
    x1, y1, x2, y2 = bbox
    h, w = y2 - y1, x2 - x1
    crop = frame[int(max(0, y1 + 0.08 * h)):int(y1 + 0.62 * h), int(max(0, x1 - 0.05 * w)):int(x2 + 0.05 * w)]
    scale = max(1.0, 240 / max(1, crop.shape[0]))
    return cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


def rekognition_text(jpegs: list[bytes]) -> list[list[dict]]:
    import boto3
    client = boto3.client("rekognition", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    call = lambda b: client.detect_text(Image={"Bytes": b})["TextDetections"]
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(call, jpegs))


def vlm_read(jpegs: list[bytes]) -> list[dict]:
    """Per crop {"n": jersey number or None, "k": light/dark/ref/other} from Qwen3-VL, 8 crops per request."""
    import boto3
    from botocore.config import Config
    client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-east-1"),
                          config=Config(retries={"max_attempts": 8, "mode": "adaptive"}))

    def strip(chunk: list[bytes]) -> list[dict]:
        cells = []
        for i, b in enumerate(chunk):
            img = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)
            scale = min(160 / img.shape[1], 260 / img.shape[0])
            cell = np.zeros((260, 160, 3), np.uint8)
            small = cv2.resize(img, None, fx=scale, fy=scale)
            cell[:small.shape[0], :small.shape[1]] = small
            cv2.putText(cell, str(i + 1), (4, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            cells.append(cell)
        jpg = cv2.imencode(".jpg", np.hstack(cells), [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
        reply = client.converse(modelId=VLM_MODEL, inferenceConfig={"maxTokens": 200, "temperature": 0}, messages=[
            {"role": "user", "content": [{"image": {"format": "jpeg", "source": {"bytes": jpg}}},
                                         {"text": VLM_PROMPT.format(n=len(chunk))}]}])
        text = reply["output"]["message"]["content"][0]["text"]
        empty = {"n": None, "k": None}
        try:
            values = json.loads(text[text.index("{"):text.rindex("}") + 1])["crops"]
        except (ValueError, KeyError):
            return [empty] * len(chunk)
        out = []
        for v in values if isinstance(values, list) else []:
            v = v if isinstance(v, dict) else {}
            n = str(v.get("n")).strip() if v.get("n") is not None else None
            out.append({"n": n if n and re.fullmatch(r"\d{1,2}", n) else None,
                        "k": v.get("k") if v.get("k") in KINDS else None})
        return (out + [empty] * len(chunk))[:len(chunk)]

    chunks = [jpegs[i:i + 8] for i in range(0, len(jpegs), 8)]
    with ThreadPoolExecutor(6) as pool:
        return [n for part in pool.map(strip, chunks) for n in part]


def fill_names(roster: dict | None) -> None:
    """Fill missing player name/id from the saved official NBA rosters (data/nba), by (team, jersey number)."""
    files = sorted((Path(__file__).parent / "data" / "nba").glob("rosters_*.json"), reverse=True)
    want = str((roster or {}).get("season") or "")[:4]  # optional roster.season e.g. "2025"; default newest file
    path = next((f for f in files if want and f.stem.endswith(want)), files[0] if files else None)
    if not path:
        return
    table = json.loads(path.read_text())["teams"]
    norm = lambda n: str(n).lstrip("0") or "0"  # shortcut: "00" and "0" collapse, wrong only if one team has both
    for team in (roster or {}).get("teams", []):
        known = {norm(p["number"]): p for p in table.get(team["abbr"], [])}
        for p in team.get("players", []):
            hit = known.get(norm(p["number"]))
            if hit and not p.get("name"):
                p.update(name=hit["name"], player_id=hit["player_id"])


def cached(run_dir: Path, name: str, fn, items: list[bytes]) -> list:
    """Memoise a per-crop AWS call by crop hash: re-runs after a human fix don't pay again."""
    path = run_dir / f"{name}_cache.json"
    cache = json.loads(path.read_text()) if path.exists() else {}
    keys = [hashlib.sha1(b).hexdigest() for b in items]
    todo = [i for i, k in enumerate(keys) if k not in cache]
    for i, value in zip(todo, fn([items[i] for i in todo]) if todo else []):
        cache[keys[i]] = value
    path.write_text(json.dumps(cache))
    return [cache[k] for k in keys]


def split_points(readings: list[tuple[int, str, float]], overlap_at: dict[int, float]) -> list[int]:
    """Frames where a track should be cut because its jersey readings switch number.

    readings: (frame, number, weight). A number must be read at least twice in a row to count,
    so one misread does not split a track. The cut goes where the box overlapped another
    person most between the two runs (that is where the tracker swapped).
    """
    runs = []  # [number, first_f, last_f, count]
    for f, n, _ in sorted(readings):
        if runs and runs[-1][0] == n:
            runs[-1][2], runs[-1][3] = f, runs[-1][3] + 1
        else:
            runs.append([n, f, f, 1])
    solid = [r for r in runs if r[3] >= 2]
    cuts = []
    for a, b in zip(solid, solid[1:]):
        if a[0] != b[0] and b[1] > a[2]:  # same-frame disagreement is noise, not a swap
            window = range(a[2] + 1, b[1] + 1)
            cuts.append(max(window, key=lambda f: (overlap_at.get(f, 0.0), -abs(f - (a[2] + b[1]) / 2))))
    return cuts


def stitch(pieces: list[dict], fps: float, max_gap: int = 60) -> dict[int, int]:
    """Group tracklets of the same player: same team, one ends and the next starts nearby soon after.

    pieces: {"tid", "team", "number", "start_f", "end_f", "start_xy", "end_xy"} (court feet).
    Greedy by cost; never links overlapping groups or groups with different numbers.
    Returns tid -> group id (the group's first tid).
    """
    group = {p["tid"]: p["tid"] for p in pieces}
    members = {p["tid"]: [p] for p in pieces}
    find = lambda t: t if group[t] == t else find(group[t])
    links = []
    for a in pieces:
        for b in pieces:
            gap = b["start_f"] - a["end_f"]
            if a is b or a["team"] != b["team"] or not 0 < gap <= max_gap or a["end_xy"] is None or b["start_xy"] is None:
                continue
            dist = float(np.hypot(*np.subtract(a["end_xy"], b["start_xy"])))
            if dist <= 4 + 20 * gap / fps:  # 20 ft/s covers a sprint; 4 ft covers foot-point noise
                links.append((dist + 2 * gap / fps, a["tid"], b["tid"]))
    has_next, has_prev = set(), set()
    for _, a, b in sorted(links):
        ga, gb = find(a), find(b)
        if a in has_next or b in has_prev or ga == gb:
            continue
        numbers = {m["number"] for m in members[ga] + members[gb] if m["number"]}
        overlap = any(x["start_f"] <= y["end_f"] and y["start_f"] <= x["end_f"] for x in members[ga] for y in members[gb])
        if len(numbers) > 1 or overlap:
            continue
        group[gb] = ga
        members[ga] += members.pop(gb)
        has_next.add(a); has_prev.add(b)
    return {t: find(t) for t in group}


def _samples(frames: list[dict], others: dict[int, list], n: int) -> list[dict]:
    """Up to n frames spread over the track, preferring large, unoccluded boxes."""
    usable = []
    for fr in frames:
        x1, y1, x2, y2 = fr["bbox"]
        if y2 - y1 < MIN_BOX_H or fr.get("interpolated"):  # crop only where the detector saw the player
            continue
        rest = np.array([b for b in others.get(fr["f"], []) if b != fr["bbox"]]).reshape(-1, 4)
        if len(rest) and iou(np.array([fr["bbox"]]), rest).max() > 0.05:
            continue
        usable.append(fr)
    if len(usable) <= n:
        return usable
    chunks = np.array_split(np.arange(len(usable)), n)  # one per time chunk, the tallest box in it
    return [max((usable[i] for i in c), key=lambda f: f["bbox"][3] - f["bbox"][1]) for c in chunks]


def _team_names(roster: dict | None, centers: dict[int, np.ndarray]) -> dict[int, dict]:
    """Map the two player clusters to roster teams by jersey shade or colour."""
    clusters = sorted(centers, key=lambda c: centers[c][0])  # dark first (Lab L)
    teams = (roster or {}).get("teams", [])
    if len(teams) != 2:
        return {c: {"abbr": None, "label": f"team_{'dark' if i == 0 else 'light'}"} for i, c in enumerate(clusters)}

    def lab(jersey: str) -> np.ndarray:
        if jersey in ("light", "dark"):
            return np.array([230 if jersey == "light" else 40, 128, 128], np.float32)
        rgb = np.uint8([[[int(jersey[5:7], 16), int(jersey[3:5], 16), int(jersey[1:3], 16)]]])
        return cv2.cvtColor(rgb, cv2.COLOR_BGR2LAB)[0, 0].astype(np.float32)

    cost = lambda t0, t1: np.linalg.norm(centers[clusters[0]] - lab(t0["jersey"])) + \
        np.linalg.norm(centers[clusters[1]] - lab(t1["jersey"]))
    a, b = (teams[0], teams[1]) if cost(teams[0], teams[1]) <= cost(teams[1], teams[0]) else (teams[1], teams[0])
    return {clusters[0]: {"abbr": a["abbr"], "label": a["abbr"]}, clusters[1]: {"abbr": b["abbr"], "label": b["abbr"]}}


def run(run_dir: Path, ocr=rekognition_text, vlm=vlm_read) -> dict:
    from services.worker import court
    raw = run_dir / "tracks_raw.json"  # tracker output; tracks.json is rewritten with the splits
    if not raw.exists():
        raw.write_text((run_dir / "tracks.json").read_text())
    track_doc = json.loads(raw.read_text())
    tracks = track_doc["tracks"]
    (run_dir / "tracks.json").write_text(raw.read_text())
    court.run(run_dir)
    flags = json.loads((run_dir / "court_positions.json").read_text())["tracks"]
    roster_path = run_dir / "roster.json"
    roster = json.loads(roster_path.read_text()) if roster_path.exists() else None
    fill_names(roster)
    n_frames = json.loads((run_dir / "meta.json").read_text())["frames"]
    roster_by_team = {t["abbr"]: t.get("players", []) for t in (roster or {}).get("teams", [])}
    all_numbers = {p["number"] for ps in roster_by_team.values() for p in ps} or None

    on_court = [t for t in tracks if flags.get(str(t["track_id"]), {}).get("on_court")]
    others = defaultdict(list)
    for t in tracks:
        for fr in t["frames"]:
            others[fr["f"]].append(fr["bbox"])
    want = defaultdict(list)  # frame -> [(track_id, bbox, purpose)]
    for t in on_court:
        for fr in _samples(t["frames"], others, COLOR_SAMPLES):
            want[fr["f"]].append((t["track_id"], fr["bbox"], "color"))
        n_ocr = int(np.clip(len(t["frames"]) // OCR_EVERY, OCR_MIN, OCR_MAX))
        for fr in _samples(t["frames"], others, n_ocr):
            want[fr["f"]].append((t["track_id"], fr["bbox"], "ocr"))
    colors, crops = defaultdict(list), []
    for index, frame in enumerate(iter_frames(run_dir / "normalized.mp4")):
        for tid, bbox, purpose in want.get(index, []):
            if purpose == "color":
                colors[tid].append((index, torso_color(frame, bbox)))
            else:
                jpg = cv2.imencode(".jpg", ocr_crop(frame, bbox), [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
                crops.append((tid, index, jpg))

    jpegs = [c[2] for c in crops]
    texts = cached(run_dir, "rekognition", ocr, jpegs)
    vlm_reads = cached(run_dir, "vlm", vlm, jpegs) if vlm else [{"n": None, "k": None}] * len(crops)
    readings, words, kinds = defaultdict(list), defaultdict(list), defaultdict(list)  # tid -> [...]
    for (tid, f, _), dets, vr in zip(crops, texts, vlm_reads):
        vn = vr["n"]
        if vr["k"]:
            kinds[tid].append((f, vr["k"]))
        numbers, found = parse_ocr(dets)
        readings[tid] += [(f, n, c, "rekognition") for n, c in numbers if all_numbers is None or n in all_numbers]
        if vn and (all_numbers is None or vn in all_numbers):
            readings[tid].append((f, vn, VLM_WEIGHT, "vlm"))
        words[tid] += found

    # Split tracks whose readings switch number (identity swap inside the tracker).
    next_id = max((t["track_id"] for t in tracks), default=0) + 1
    pieces = []  # (track dict, parent id)
    for t in tracks:
        if t["track_id"] not in readings:
            pieces.append((t, None))
            continue
        own = {fr["f"]: fr["bbox"] for fr in t["frames"]}
        overlap_at = {f: float(iou(np.array([b]), np.array([o for o in others[f] if o != b]).reshape(-1, 4)).max(initial=0))
                      for f, b in own.items()}
        cuts = split_points([(f, n, w) for f, n, w, _ in readings[t["track_id"]]], overlap_at)
        bounds = [-1, *cuts, n_frames + 1]
        for i, (lo, hi) in enumerate(zip(bounds, bounds[1:])):
            part = [fr for fr in t["frames"] if lo < fr["f"] <= hi] if cuts else t["frames"]
            if not part:
                continue
            tid = t["track_id"] if i == 0 else next_id
            next_id += i > 0
            pieces.append(({"track_id": tid, "frames": part, **({"split_from": t["track_id"]} if cuts else {})},
                           t["track_id"] if cuts else None))
    if any(parent for _, parent in pieces):  # tracks.json = raw tracks with identity swaps cut
        track_doc["tracks"] = [p for p, _ in pieces]
        (run_dir / "tracks.json").write_text(json.dumps(track_doc))
        court.run(run_dir)  # new track ids need their court positions and on-court flags
        flags = json.loads((run_dir / "court_positions.json").read_text())["tracks"]
    span = {p["track_id"]: (p["frames"][0]["f"], p["frames"][-1]["f"]) for p, _ in pieces}
    source = {p["track_id"]: parent or p["track_id"] for p, parent in pieces}
    in_span = lambda tid, f: span[tid][0] <= f <= span[tid][1]
    piece_colors = {tid: [c for f, c in colors[source[tid]] if in_span(tid, f)] for tid in span}
    piece_reads = {tid: [r for r in readings[source[tid]] if in_span(tid, r[0])] for tid in span}
    piece_kinds = {tid: [k for f, k in kinds[source[tid]] if in_span(tid, f)] for tid in span}

    # Team clustering: k=3 (two teams + referees); referees are the cluster with the fewest
    # bodies on screen on average (3 refs vs 5 players per team).
    lengths = {p["track_id"]: len(p["frames"]) for p, _ in pieces}
    ids = [tid for tid in span if piece_colors[tid] and flags.get(str(tid), {}).get("on_court")]
    x = np.array([np.median(piece_colors[i], axis=0) for i in ids])
    labels = weighted_kmeans(x, np.array([lengths[i] for i in ids], float), 3) if len(ids) >= 3 else np.zeros(len(ids), int)
    presence = {c: sum(lengths[i] for i, l in zip(ids, labels) if l == c) / max(1, n_frames) for c in set(labels)}
    ref_cluster = min(presence, key=presence.get) if len(presence) == 3 else None
    centers = {c: np.average(x[labels == c], axis=0, weights=[lengths[i] for i, l in zip(ids, labels) if l == c])
               for c in set(labels) if c != ref_cluster}
    names = _team_names(roster, centers)

    # The VLM's per-crop shade/role votes beat colour clustering when there are enough of them
    # (grey referee shirts and navy jerseys overlap in colour under arena light).
    shade_team = {}
    for c, t in names.items():
        shade_team["dark" if centers[c][0] == min(v[0] for v in centers.values()) else "light"] = t
    for t in (roster or {}).get("teams", []):
        if t.get("jersey") in ("light", "dark"):
            shade_team[t["jersey"]] = {"abbr": t["abbr"], "label": t["abbr"]}
    identities = {}
    for tid, label in zip(ids, labels):
        votes = piece_kinds[tid]
        kind = max(KINDS, key=votes.count) if len(votes) >= MIN_KIND_VOTES else None
        if kind == "other" or (kind is None and label == ref_cluster) or kind == "ref":
            role = "referee" if kind != "other" else "off_court"
            identities[tid] = {"role": role, "team": None, "number": None, "confidence": None,
                               "kind_votes": dict((k, votes.count(k)) for k in set(votes))}
            continue
        team = shade_team.get(kind) if kind else names.get(label)
        if team is None:
            identities[tid] = {"role": "unknown", "team": None, "number": None, "confidence": None}
            continue
        players = roster_by_team.get(team["abbr"], [])
        allowed = {p["number"] for p in players} or None
        number, share, tally = vote([(n, w) for _, n, w, _ in piece_reads[tid]], allowed)
        identities[tid] = {"role": "player", "team": team["label"], "number": number,
                           "confidence": share if number else None, "number_votes": tally,
                           "team_source": "vlm" if kind else "color",
                           "ocr_words": sorted({w for w, c in words[source[tid]] if c > 0.8})[:5]}

    # Stitch fragments of the same player and pool their votes (most "no number" boxes are a
    # short fragment of a player whose other fragments were read).
    pos = defaultdict(list)
    for fr in json.loads((run_dir / "court_positions.json").read_text())["frames"]:
        for pl in fr["players"]:
            pos[pl["track_id"]].append((pl["x"], pl["y"]))
    edge = lambda tid, sl: tuple(np.median(np.array(pos[tid][sl]), axis=0)) if pos.get(tid) else None
    players_now = [tid for tid, v in identities.items() if v["role"] == "player"]
    groups = stitch([{"tid": tid, "team": identities[tid]["team"], "number": identities[tid]["number"],
                      "start_f": span[tid][0], "end_f": span[tid][1],
                      "start_xy": edge(tid, slice(0, 5)), "end_xy": edge(tid, slice(-5, None))} for tid in players_now],
                    json.loads((run_dir / "meta.json").read_text())["fps"])
    by_group = defaultdict(list)
    for tid in players_now:
        by_group[groups[tid]].append(tid)
    for gid, tids in by_group.items():
        if len(tids) < 2:
            continue
        team = identities[gid]["team"]
        allowed = {p["number"] for p in roster_by_team.get(team, [])} or None
        number, share, tally = vote([(n, w) for t in tids for _, n, w, _ in piece_reads[t]], allowed)
        for t in tids:
            identities[t].update(number=number, confidence=share if number else None, number_votes=tally, group=gid)

    # Two tracks cannot be the same player at the same time: keep the better-supported one.
    claims = defaultdict(list)
    for tid, v in identities.items():
        if v.get("number"):
            claims[(v["team"], v["number"])].append(tid)
    for (team, number), tids in claims.items():
        tids.sort(key=lambda t: -identities[t]["number_votes"].get(number, 0))
        kept = []
        for tid in tids:
            if any(span[tid][0] <= span[k][1] - 5 and span[k][0] <= span[tid][1] - 5 for k in kept):
                identities[tid].update(number=None, confidence=None, conflict_with=kept[0])
            else:
                kept.append(tid)
    for v in identities.values():
        player = next((p for p in roster_by_team.get(v.get("team"), []) if p["number"] == v.get("number")), None)
        v.update(player_id=player and player.get("player_id"), name=player and player.get("name"))
    for tid in span:
        identities.setdefault(tid, {"role": "off_court" if not flags.get(str(tid), {}).get("on_court") else "unknown",
                                    "team": None, "number": None, "confidence": None})
    doc = {"source": "estimate: jersey-colour clustering + Rekognition DetectText + Qwen3-VL votes per track",
           "ocr_crops": len(crops), "splits": sum(1 for _, parent in pieces if parent) - len({parent for _, parent in pieces if parent}),
           "confirmed": False,
           "tracks": {str(k): {**v, "track_id": k, "frames": lengths.get(k, 0), "start_f": span[k][0], "end_f": span[k][1],
                               **({"split_from": source[k]} if source[k] != k else {})}
                      for k, v in sorted(identities.items())}}
    (run_dir / "identities.json").write_text(json.dumps(doc, indent=2))
    return doc
