"""Stage 9: storyboard. The AgentCore storyboard agent turns facts into continuous tactical beats (one per 2-4 s).

The agent sees structured on-court facts only (events, metrics, identities; no official stats). A validator
then rejects any beat that cites a number that is not in those facts, names a player that is not
tracked, or breaks timing; the agent gets one retry with the errors, then offending lines are dropped.
"""
import json
import os
import re
import uuid
from pathlib import Path

HARNESS_ARN = os.environ.get("STORYBOARD_HARNESS_ARN", "")
MODEL = os.environ.get("STORYBOARD_MODEL_ID", "global.anthropic.claude-sonnet-4-6")
OVERLAYS = ["name_tags", "ball_ring", "pressure_links", "spacing_hull", "paint_count", "shot_card", "minimap"]
SYSTEM = ("You are an NBA tactical analyst calling one possession live, like a coach on the broadcast. You describe "
          "what players do on the court: movement, spacing, screens, cuts, help defense, ball movement. You use ONLY the "
          "facts you are given and never invent statistics, names, outcomes or context.")
INSTRUCTIONS = """FACTS (JSON) for one possession clip of {duration:.1f} s:
{facts}

Call this possession as continuous tactical play-by-play: one short line every 2-4 s, from the start of the clip to
the end, describing what the players are doing on the court and why it matters (who handles the ball, screens and
who sets them, cuts, drives, how the defense rotates or helps, spacing, open shooters, how the play ends). Rules:
- Beats are in time order, back to back with no gaps, each 2-4 s long, inside 0..{duration:.1f} s, aligned to the events.
  Use about {beats} beats.
- Numbers: only jersey numbers and values in FACTS; write "estimated" next to video estimates. At most two beats may
  cite one official_season_stats value of the key player (say "this season"), tied to what he does in that beat.
- Refer to players by call_as (last name + number, e.g. "Christie #00") when FACTS gives one; otherwise as team +
  number, e.g. "Houston's #10". Only the team in possession runs offensive actions; never credit a defender with them.
- Commentary is spoken in the beat's window: at most 2.4 words per second of beat (a 3 s beat gets <= 7 words),
  plain English, present tense, energetic but precise. Do not repeat the previous line.
- headline: <= 5 words naming the tactical action (e.g. "High pick-and-roll"), or "" when nothing new happens.
- overlays: choose from {overlays}. focus: player labels exactly as in FACTS (e.g. "HOU#10").
Reply with JSON only:
{{"title": "<= 8 words", "beats": [{{"start": s, "end": s, "headline": "...", "commentary": "...",
 "focus": ["HOU#10"], "overlays": ["name_tags"]}}],
 "summary": ["<= 12 words on the tactics", "...", "..."]}}"""
NUMBER = re.compile(r"\d+(?:\.\d+)?")


OFFENSIVE = {"pass", "drive", "screen", "cut", "shot", "post_up", "dribble_handoff"}


def plausible(event: dict, metrics: dict) -> bool:
    """Offensive actions by the team that is defending at that moment are VLM mistakes: drop them."""
    if event["type"] not in OFFENSIVE or not event.get("actor"):
        return True
    series = metrics.get("series") or []
    if not series:
        return True
    row = min(series, key=lambda r: abs(r["t"] - event["t"]))
    return event["actor"].split("#")[0].rstrip("?") == row.get("offense")


def trusted_name(v: dict) -> bool:
    """Human-confirmed, or joined from the official roster on a solid jersey read (Latin script for the broadcast)."""
    name = v.get("name") or ""
    return bool(name) and name.isascii() and (v.get("confirmed") or (
        v.get("name_source") == "official_roster" and (v.get("confidence") or 0) >= 0.9))


def facts(run_dir: Path) -> dict:
    meta = json.loads((run_dir / "meta.json").read_text())
    identities = json.loads((run_dir / "identities.json").read_text())["tracks"]
    events = json.loads((run_dir / "events.json").read_text())
    metrics = json.loads((run_dir / "metrics.json").read_text())
    possession = json.loads((run_dir / "possession_data.json").read_text())
    players = {}
    for v in identities.values():
        if v.get("role") == "player" and v.get("number"):
            label = f"{v['team']}#{v['number']}"
            p = players.setdefault(label, {"label": label, "team": v["team"], "number": v["number"], "name": None,
                                           "source": "estimated video jersey OCR"})
            if trusted_name(v):
                p.update(name=v["name"], call_as=f"{v['name'].split()[-1]} #{v['number']}",
                         source="human-confirmed identity" if v.get("confirmed") else "official roster by jersey number")
    for p in possession.get("players_on_video", []):  # official season stats of the named players
        label = f"{p['team']}#{p['number']}"
        if label in players and players[label]["name"] and p.get("stats"):
            players[label]["official_season_stats"] = {k: v for k, v in p["stats"].items() if k.startswith(("gravity.", "win_impact.", "shot_difficulty."))}
    return {
        "clip": {"duration_s": round(meta["duration"], 1), "period": events.get("period"),
                 "game_clock_start_s": possession.get("clock_range_s", [None])[0] if possession.get("clock_range_s") else None,
                 "game_clock_end_s": possession.get("clock_range_s", [None, None])[1] if possession.get("clock_range_s") else None},
        "possession": {"offense_at_start": metrics.get("offense_at_start"), "changes": metrics.get("possession_changes")},
        "players": list(players.values()),
        "events": [{k: e.get(k) for k in ("t", "type", "actor", "target", "description", "confidence", "made")}
                   for e in events.get("events", []) if plausible(e, metrics)],
        "score_changes": [{k: c[k] for k in ("t", "points", "team")} for c in events.get("score_changes", [])],
        "video_metrics": {"source": "estimated from video tracking", "summary": metrics.get("summary"),
                          "key_moments": metrics.get("key_moments")},
    }


def numbers_in(obj) -> set[float]:
    found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found |= numbers_in(k) | numbers_in(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= numbers_in(v)
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, (int, float)):
        found.add(round(float(obj), 3))
    else:
        found |= {round(float(n), 3) for n in NUMBER.findall(str(obj))}
    return found


def max_beats(duration: float) -> int:
    return max(6, int(duration / 2) + 1)


def validate(board: dict, fact: dict) -> list[str]:
    """Problems that make a storyboard unusable or unfaithful; empty list = OK."""
    errors, allowed = [], numbers_in(fact)
    labels = {p["label"] for p in fact["players"]}
    allowed |= {float(p["number"]) for p in fact["players"]}
    duration = fact["clip"]["duration_s"]
    beats = board.get("beats")
    if not isinstance(beats, list) or not 3 <= len(beats) <= max_beats(duration):
        return [f"need 3-{max_beats(duration)} beats"]
    prev_end = 0.0
    for i, b in enumerate(beats):
        try:
            start, end = float(b["start"]), float(b["end"])
        except (KeyError, TypeError, ValueError):
            errors.append(f"beat {i}: start/end missing")
            continue
        if not (0 <= start < end <= duration + 0.5) or start < prev_end - 0.25 or end - start < 1.5:
            errors.append(f"beat {i}: bad timing {start}-{end}")
        prev_end = end
        for f in b.get("focus") or []:
            if f not in labels:
                errors.append(f"beat {i}: unknown player {f}")
        texts = [b.get("headline", ""), b.get("commentary", "")]
        if b.get("stat"):
            texts += [str(b["stat"].get("label", "")), str(b["stat"].get("value", ""))]
        for text in texts:
            for n in NUMBER.findall(str(text)):
                if round(float(n), 3) not in allowed:
                    errors.append(f"beat {i}: number {n} not in facts")
        words = len(str(b.get("commentary", "")).split())
        if words > 2.6 * (end - start) + 2:
            errors.append(f"beat {i}: commentary has {words} words for a {end - start:.1f} s beat (max {int(2.6 * (end - start) + 2)})")
    for line in board.get("summary", []):
        for n in NUMBER.findall(str(line)):
            if round(float(n), 3) not in allowed:
                errors.append(f"summary: number {n} not in facts")
    return errors


def _parse(text: str) -> dict:
    return json.loads(text[text.index("{"):text.rindex("}") + 1])


def ask_agent(messages: list[dict]) -> tuple[str, str]:
    """Storyboard agent on AgentCore (Harness); direct Bedrock only if no harness is configured."""
    import boto3
    region = os.environ.get("AWS_REGION", "us-east-1")
    if HARNESS_ARN:
        client = boto3.client("bedrock-agentcore", region_name=region)
        response = client.invoke_harness(harnessArn=HARNESS_ARN, runtimeSessionId=str(uuid.uuid4()), messages=messages)
        parts = []
        for event in response["stream"]:
            delta = event.get("contentBlockDelta", {}).get("delta", {})
            if delta.get("text"):
                parts.append(delta["text"])
            for key in ("internalServerException", "validationException", "runtimeClientError"):
                if key in event:
                    raise RuntimeError(event[key])
        return "".join(parts), "agentcore_harness"
    client = boto3.client("bedrock-runtime", region_name=region)
    reply = client.converse(modelId=MODEL, system=[{"text": SYSTEM}], messages=messages,
                            inferenceConfig={"maxTokens": 3000, "temperature": 0.2})
    return reply["output"]["message"]["content"][0]["text"], "bedrock_converse"


def scrub(board: dict, fact: dict) -> dict:
    """Last resort after a failed retry: drop sentences/stats that cite unknown numbers."""
    allowed = numbers_in(fact) | {float(p["number"]) for p in fact["players"]}
    ok = lambda text: all(round(float(n), 3) in allowed for n in NUMBER.findall(str(text)))
    labels = {p["label"] for p in fact["players"]}
    for b in board["beats"]:
        b["commentary"] = " ".join(s for s in re.split(r"(?<=[.!?])\s+", str(b.get("commentary", ""))) if ok(s))
        if len(b["commentary"].split()) > 2.6 * (float(b["end"]) - float(b["start"])) + 2:
            b["commentary"] = ""
        if not ok(b.get("headline", "")):
            b["headline"] = ""
        if b.get("stat") and not (ok(b["stat"].get("label")) and ok(b["stat"].get("value"))):
            b["stat"] = None
        b["focus"] = [f for f in b.get("focus") or [] if f in labels]
    board["summary"] = [s for s in board.get("summary", []) if ok(s)]
    return board


def run(run_dir: Path, agent=ask_agent) -> dict:
    fact = facts(run_dir)
    prompt = INSTRUCTIONS.format(duration=fact["clip"]["duration_s"], facts=json.dumps(fact, ensure_ascii=False),
                                 overlays=", ".join(OVERLAYS), beats=max(3, round(fact["clip"]["duration_s"] / 3)))
    messages = [{"role": "user", "content": [{"text": prompt}]}]
    text, engine = agent(messages)
    try:
        board, errors = _parse(text), []
        errors = validate(board, fact)
    except (ValueError, KeyError) as error:
        board, errors = None, [f"invalid JSON: {error}"]
    attempts = 1
    if errors:  # one retry with the validator's findings
        messages += [{"role": "assistant", "content": [{"text": text}]},
                     {"role": "user", "content": [{"text": "Fix these problems and reply with the full JSON only:\n- "
                                                            + "\n- ".join(errors[:20])}]}]
        text, engine = agent(messages)
        attempts = 2
        try:
            board = _parse(text)
            errors = validate(board, fact)
        except (ValueError, KeyError) as error:
            errors = [f"invalid JSON: {error}"]
    if board is None or "beats" not in board:
        raise RuntimeError(f"Storyboard agent returned no usable JSON: {errors[:3]}")
    if errors:
        board = scrub(board, fact)
        remaining = validate(board, fact)
        if remaining:
            raise RuntimeError(f"Storyboard failed validation after retry: {remaining[:3]}")
    for b in board["beats"]:
        b["overlays"] = [o for o in b.get("overlays") or [] if o in OVERLAYS]
    board.update(engine=engine, attempts=attempts, validation_errors_before_scrub=errors,
                 note="AI-generated commentary; numbers are limited to the supplied facts")
    (run_dir / "storyboard_facts.json").write_text(json.dumps(fact, indent=1, ensure_ascii=False))
    (run_dir / "storyboard.json").write_text(json.dumps(board, indent=1, ensure_ascii=False))
    return board
