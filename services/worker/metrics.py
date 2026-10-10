"""Stage 8: derived spatial metrics from court positions (all video-derived estimates, in feet).

- spacing: offense convex-hull area
- defenders in the paint, mean defender distance to the rim (collapse)
- ball holder (ball detections + VLM actions) and closest-defender distance
- DPS-lite pressure: defender closeness x "between attacker and rim", after NBA's published
  Defensive Pressure idea (distance + basket-line sub-scores only), and Hungarian matchups
"""
import json
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

HOOP_X = 41.75
SAMPLE_EVERY = 3  # frames; 10 Hz series is plenty for overlays and story


def pressure(att: np.ndarray, dfn: np.ndarray, rim: np.ndarray) -> float:
    """0-1: high when the defender is close and between the attacker and the rim."""
    gap = np.linalg.norm(dfn - att)
    closeness = max(0.0, 1 - gap / 10)
    to_rim, to_def = rim - att, dfn - att
    cos = float(np.dot(to_rim, to_def) / (np.linalg.norm(to_rim) * gap + 1e-6))
    return round(closeness * (0.6 + 0.4 * max(0.0, cos)), 3)


def hull_area(points: np.ndarray) -> float:
    if len(points) < 3:
        return 0.0
    return float(cv2.contourArea(cv2.convexHull(np.float32(points))))


def smooth(series: dict[int, tuple[float, float]], window: int = 5) -> dict[int, np.ndarray]:
    """Median filter a track's (x, y) over neighbouring frames (foot points jitter)."""
    frames = sorted(series)
    out = {}
    for i, f in enumerate(frames):
        near = [series[g] for g in frames[max(0, i - window // 2): i + window // 2 + 1] if abs(g - f) <= window]
        out[f] = np.median(np.array(near), axis=0)
    return out


def holder_timeline(events: dict, fps: float, n_frames: int) -> dict[int, str]:
    """Frame -> player label holding the ball (ball detections, VLM pass/drive/shot actors)."""
    reads = [(h["f"], f"{h['team']}#{h['number']}") for h in events.get("ball_holders", []) if h.get("number")]
    for e in events.get("events", []):
        if e["type"] in ("pass", "drive", "shot", "post_up", "dribble_handoff") and e.get("actor") and "#" in e["actor"]:
            reads.append((int(e["t"] * fps), e["actor"]))
            if e["type"] == "pass" and e.get("target") and "#" in e["target"]:
                reads.append((int(e["t"] * fps) + int(0.6 * fps), e["target"]))
    reads.sort()
    out, i = {}, 0
    for f in range(n_frames):
        while i + 1 < len(reads) and reads[i + 1][0] <= f:
            i += 1
        if reads and reads[i][0] <= f and f - reads[i][0] <= 1.5 * fps:
            out[f] = reads[i][1]
    return out


OFFENSIVE_ACTIONS = ("pass", "drive", "shot", "post_up", "dribble_handoff", "screen", "cut")


def possession_owner(events: dict, fps: float, n_frames: int, default: str | None, teams: list[str]) -> dict[int, str]:
    """Frame -> offense team from robust signals only.

    A rebound, turnover or made basket changes possession at once (after a basket the other
    team has the ball; the scorer owned it from the shot before). A lone offensive action by the
    other team does not (one mis-attributed VLM action); two in a row do. Loose ball boxes are
    not used: a ball near a defender is not a change of possession.
    """
    other = lambda t: next((x for x in teams if x != t), None)
    team = lambda e: e["actor"].split("#")[0].rstrip("?") if e.get("actor") else None
    evs = sorted(events.get("events", []), key=lambda e: e["t"])
    hard = [(e["t"], team(e)) for e in evs if e["type"] in ("rebound", "turnover") and team(e) in teams]
    for c in events.get("score_changes", []):
        prior = [e for e in evs if e["type"] == "shot" and 0 <= c["t"] - e["t"] <= 6]
        scorer = c.get("team") if c.get("team") in teams else (team(prior[-1]) if prior and team(prior[-1]) else None)
        if scorer is None:  # logo scorebug: the team that had the ball just before scored
            scorer = next((team(e) for e in reversed(evs) if e["t"] <= c["t"] and team(e) in teams), None)
        if scorer in teams:
            hard.append((prior[-1]["t"] if prior else c["t"] - 2, scorer))
            hard.append((c["t"] + 0.1, other(scorer)))
    soft = [(e["t"], team(e)) for e in evs if e["type"] in OFFENSIVE_ACTIONS and team(e) in teams]
    changes, owner = sorted(hard), default
    holders = [(h["f"] / fps, h["team"]) for h in events.get("ball_holders", []) if h.get("team") in teams]
    for (t1, a), (t2, b) in zip(soft, soft[1:]):  # two consecutive actions by the same team ...
        near = [tm for t, tm in holders if t1 - 1 <= t <= t2 + 1]
        if a == b and near and near.count(b) * 2 > len(near):  # ... that the ball detections agree with
            changes.append((t2, b))
    changes.sort()
    out, i = {}, 0
    for f in range(n_frames):
        while i < len(changes) and changes[i][0] * fps <= f:
            owner = changes[i][1]
            i += 1
        out[f] = owner
    return out


def run(run_dir: Path) -> dict:
    meta = json.loads((run_dir / "meta.json").read_text())
    fps, n_frames = meta["fps"], meta["frames"]
    identities = json.loads((run_dir / "identities.json").read_text())["tracks"]
    positions = json.loads((run_dir / "court_positions.json").read_text())["frames"]
    events = json.loads((run_dir / "events.json").read_text())
    possession = json.loads((run_dir / "possession_data.json").read_text())

    raw = defaultdict(dict)  # player label (or team?track) -> frame -> (x, y)
    team_of = {}
    for fr in positions:
        for p in fr["players"]:
            ident = identities.get(str(p["track_id"]), {})
            if ident.get("role") != "player" or not ident.get("team") or not p["in_bounds"]:
                continue
            key = f"{ident['team']}#{ident['number']}" if ident.get("number") else f"{ident['team']}?{p['track_id']}"
            raw[key][fr["f"]] = (p["x"], p["y"])
            team_of[key] = ident["team"]
    pos = {k: smooth(v) for k, v in raw.items()}
    teams = sorted(set(team_of.values()))
    default_offense = possession.get("offense_team") if possession.get("offense_team") in teams else (teams[0] if teams else None)
    other = lambda t: next((x for x in teams if x != t), None)
    # Ball holders must be on the team that has the ball.
    owner = possession_owner(events, fps, n_frames, default_offense, teams)
    holders = {f: h for f, h in holder_timeline(events, fps, n_frames).items() if h.split("#")[0] == owner.get(f)}
    # The two teams attack opposite rims: take the side where the starting offense plays.
    rims = {}
    xs = [xy[0] for k, s in pos.items() if team_of[k] == default_offense for f, xy in s.items() if owner.get(f) == default_offense]
    if default_offense:
        rims[default_offense] = np.array([HOOP_X if not xs or np.median(xs) >= 0 else -HOOP_X, 0.0])
        if other(default_offense):
            rims[other(default_offense)] = -rims[default_offense]

    series = []
    for f in range(0, n_frames, SAMPLE_EVERY):
        offense = owner.get(f)
        defense = other(offense)
        rim = rims.get(offense, np.array([HOOP_X, 0.0]))
        side = np.sign(rim[0])
        here = {k: s[f] for k, s in pos.items() if f in s}
        # An unnumbered fragment on top of a numbered teammate is the same body: drop it.
        for k in [k for k in here if "?" in k]:
            if any("#" in j and team_of[j] == team_of[k] and np.linalg.norm(here[j] - here[k]) < 1.5 for j in here):
                del here[k]
        att = {k: xy for k, xy in here.items() if team_of[k] == offense}
        dfn = {k: xy for k, xy in here.items() if team_of[k] == defense}
        row = {"t": round(f / fps, 2), "f": f, "offense": offense, "n_offense": len(att), "n_defense": len(dfn),
               "spacing_ft2": round(hull_area(np.array(list(att.values()))), 1) if len(att) >= 3 else None,
               "defenders_in_paint": sum(1 for x, y in dfn.values() if side * x >= 28 and abs(y) <= 8),
               "def_dist_to_rim_ft": round(float(np.mean([np.linalg.norm(np.array(xy) - rim) for xy in dfn.values()])), 1)
               if dfn else None}
        holder = holders.get(f)
        if holder in here and dfn:
            gaps = {k: float(np.linalg.norm(np.array(xy) - here[holder])) for k, xy in dfn.items()}
            closest = min(gaps, key=gaps.get)
            row.update(holder=holder, holder_dist_to_rim_ft=round(float(np.linalg.norm(here[holder] - rim)), 1),
                       closest_defender=closest, closest_defender_ft=round(gaps[closest], 1))
        if att and dfn:
            a_keys, d_keys = list(att), list(dfn)
            m = np.array([[pressure(np.array(att[a]), np.array(dfn[d]), rim) for d in d_keys] for a in a_keys])
            rows, cols = linear_sum_assignment(-m)
            row["matchups"] = [[a_keys[r], d_keys[c], float(m[r, c])] for r, c in zip(rows, cols)]
            row["team_pressure"] = round(float(m[rows, cols].mean()), 3)
        series.append(row)

    key_moments = []
    shots = [e for e in events.get("events", []) if e["type"] == "shot"]
    for shot in sorted(shots, key=lambda e: e["t"]):
        near = min(series, key=lambda r: abs(r["t"] - shot["t"]))
        moment = {"type": "shot", "t": shot["t"], "shooter": shot.get("actor"), "made": shot.get("made"),
                  "offense": near["offense"]}
        shooter, f = shot.get("actor"), near["f"]
        # Distances only for score-confirmed shots: the VLM's shot time is +-0.5 s.
        if shot.get("made") and shooter in pos and f in pos[shooter]:
            at = pos[shooter][f]
            rim = rims.get(near["offense"], np.array([HOOP_X, 0.0]))
            dfn = {k: s[f] for k, s in pos.items() if f in s and team_of[k] == other(near["offense"])}
            moment["shot_distance_ft"] = round(float(np.linalg.norm(at - rim)), 1)
            if dfn:
                closest = min(dfn, key=lambda k: np.linalg.norm(dfn[k] - at))
                moment.update(closest_defender=closest, closest_defender_ft=round(float(np.linalg.norm(dfn[closest] - at)), 1))
        key_moments.append(moment)
    spaced = [r for r in series if r["spacing_ft2"] and r["n_offense"] == 5]
    if spaced:
        best = max(spaced, key=lambda r: r["spacing_ft2"])
        key_moments.append({"type": "max_spacing", "t": best["t"], "offense": best["offense"], "spacing_ft2": best["spacing_ft2"]})
    collapse = [r for r in series if r["n_defense"] >= 4]
    if collapse:
        best = max(collapse, key=lambda r: (r["defenders_in_paint"], -(r["def_dist_to_rim_ft"] or 99)))
        key_moments.append({"type": "max_collapse", "t": best["t"], "defense": other(best["offense"]),
                            "defenders_in_paint": best["defenders_in_paint"], "def_dist_to_rim_ft": best["def_dist_to_rim_ft"]})
    full = [r["spacing_ft2"] for r in spaced]
    changes = [{"t": r["t"], "offense": r["offense"]} for prev, r in zip(series, series[1:]) if r["offense"] != prev["offense"]]
    doc = {
        "source": "video-derived estimates from court positions (ft); not official tracking data",
        "offense_at_start": series[0]["offense"] if series else None, "possession_changes": changes,
        "attacking_rim_x": {t: float(r[0]) for t, r in rims.items()},
        "summary": {"avg_spacing_ft2": round(float(np.mean(full)), 1) if full else None,
                    "max_defenders_in_paint": max((r["defenders_in_paint"] for r in series), default=None),
                    "frames_with_5v5": sum(1 for r in series if r["n_offense"] == 5 and r["n_defense"] == 5)},
        "key_moments": key_moments,
        "series": series,
    }
    (run_dir / "metrics.json").write_text(json.dumps(doc))
    return doc
