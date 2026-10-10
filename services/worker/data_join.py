"""Stage 7: join official deep-court data to what the video shows.

Input (optional): official_data.json, uploaded by the user. The expected shape is what
data_extraction/build_possession.py writes:
  {"game": {...}, "period": 4,
   "players": [{"player_id", "name", "team", "number", "stats": {<official stat>: value}}],
   "actions": [{"clock": "1:42" | clock_s, "period", "team", "player_id", "type", "description", ...}],
   "team_stats": {...}, "source": "..."}
Anything else is kept verbatim as a raw excerpt (the storyboard may cite it; nothing is invented).

Output possession_data.json + names/player ids written onto identities.json by (team, number).
"""
import json
from collections import Counter
from pathlib import Path

from services.worker.events import video_time_for_clock


def clock_seconds(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().upper().removeprefix("PT").removesuffix("S")
        if ":" in text:
            m, s = text.split(":", 1)
            return int(m) * 60 + float(s)
        if "M" in text:  # ISO-like "PT01M42.00S" from the NBA live feed
            m, s = text.split("M", 1)
            return int(m) * 60 + float(s or 0)
        try:
            return float(text)
        except ValueError:
            return None
    return None


def offense_team(events: dict, identities: dict, official: dict | None) -> tuple[str | None, str]:
    """Team with the ball: official possession team, else who acts in passes/drives/shots."""
    if official and official.get("offense_team"):
        return official["offense_team"], "official"
    votes = Counter()
    for e in events.get("events", []):
        if e["type"] in ("pass", "drive", "shot", "post_up", "dribble_handoff") and e.get("actor"):
            votes[e["actor"].split("#")[0].rstrip("?")] += e["confidence"]
    for h in events.get("ball_holders", []):
        if h.get("team"):
            votes[h["team"]] += 0.2
    return (votes.most_common(1)[0][0], "inferred_from_video") if votes else (None, "unknown")


def run(run_dir: Path) -> dict:
    events = json.loads((run_dir / "events.json").read_text())
    ident_doc = json.loads((run_dir / "identities.json").read_text())
    identities = ident_doc["tracks"]
    raw_path = run_dir / "official_data.json"
    official = None
    if raw_path.exists():
        try:
            official = json.loads(raw_path.read_text())
        except json.JSONDecodeError:
            official = {"raw_text": raw_path.read_text()[:20000]}
    structured = isinstance(official, dict) and isinstance(official.get("players"), list)
    samples = [(s["t"], s["clock_s"]) for s in events.get("clock_samples", [])]
    game = (official or {}).get("game") if structured else None
    if isinstance(game, dict) and game.get("away") and game.get("home"):
        # Logo scorebugs give no team text; NBA broadcast scorebugs list the away team first, home second.
        for c in events.get("score_changes", []):
            if not c.get("team") and c.get("slot") in (0, 1):
                c["team"] = (game["away"], game["home"])[c["slot"]]
        (run_dir / "events.json").write_text(json.dumps(events, indent=2))

    players = []
    if structured:
        for p in official["players"]:
            if isinstance(p, dict) and p.get("team") and p.get("number") is not None:
                players.append({**p, "number": str(p["number"])})
    by_key = {(p["team"], p["number"]): p for p in players}
    named = 0
    for v in identities.values():
        p = by_key.get((v.get("team"), v.get("number")))
        if v.get("role") == "player" and p:
            v.update(name=p.get("name"), player_id=p.get("player_id"), name_source="official_roster")
            named += 1
    if named:
        ident_doc["names_joined"] = named
        (run_dir / "identities.json").write_text(json.dumps(ident_doc, indent=2))

    actions = []
    for a in (official or {}).get("actions", []) if structured else []:
        clock = clock_seconds(a.get("clock_s", a.get("clock")))
        t = video_time_for_clock(samples, clock) if clock is not None else None
        actions.append({**a, "clock_s": clock, "video_t": t})
    team, team_source = offense_team(events, identities, official if structured else None)
    on_court = sorted({(v["team"], v["number"]) for v in identities.values() if v.get("role") == "player" and v.get("number")})
    doc = {
        "source": (official or {}).get("source", "uploaded official data") if official else "no official data uploaded",
        "structured": structured,
        "game": (official or {}).get("game") if structured else None,
        "period": events.get("period"),
        "clock_range_s": [samples[0][1], samples[-1][1]] if samples else None,
        "offense_team": team, "offense_team_source": team_source,
        "players_on_video": [{"team": t, "number": n, **({k: by_key[(t, n)].get(k) for k in ("name", "player_id", "stats")}
                                                         if (t, n) in by_key else {})} for t, n in on_court],
        "actions_in_clip": [a for a in actions if a["video_t"] is not None],
        "team_stats": (official or {}).get("team_stats") if structured else None,
        "raw_excerpt": None if structured or official is None else json.dumps(official)[:8000],
    }
    (run_dir / "possession_data.json").write_text(json.dumps(doc, indent=1))
    return doc
