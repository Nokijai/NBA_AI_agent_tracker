"""Build official_data.json for one possession from NBA.com's live data feeds (stage 7 input).

Run from a normal (non-VPN, non-AWS) connection: NBA.com blocks datacenter IPs.
  python data_extraction/build_possession.py --game-id 0022500612 --period 4 --clock-from 1:52 --clock-to 1:30 \
      --out possession.json [--extra season_stats.json]
Then upload possession.json as "official deep-court data" in the web UI.

Sources: cdn.nba.com liveData boxscore (jersey numbers, names, game box score) and playbyplay
(actions with game clock). --extra merges any per-player official numbers you exported yourself
(e.g. Gravity / xFG% / Leverage from nba.com Inside the Game) as {"<personId>": {"stat": value}}.
Status: written against the documented feed shape; NOT exercised end-to-end from the build machine
because NBA.com returned 403 there.
"""
import argparse
import json
import sys
import urllib.request

FEED = "https://cdn.nba.com/static/json/liveData/{kind}/{kind}_{game_id}.json"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.nba.com/"}
BOX_STATS = ("points", "assists", "reboundsTotal", "fieldGoalsMade", "fieldGoalsAttempted", "threePointersMade",
             "threePointersAttempted", "steals", "blocks", "turnovers", "plusMinusPoints")


def fetch(kind: str, game_id: str) -> dict:
    req = urllib.request.Request(FEED.format(kind=kind, game_id=game_id), headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def clock_s(text: str) -> float:
    """'1:42' or 'PT01M42.00S' -> seconds."""
    text = text.strip().upper()
    if text.startswith("PT"):
        minutes, rest = text[2:].split("M")
        return int(minutes) * 60 + float(rest.rstrip("S") or 0)
    m, s = text.split(":")
    return int(m) * 60 + float(s)


def build(box: dict, pbp: dict, period: int, start: float, end: float, extra: dict) -> dict:
    game = box["game"]
    players = []
    for side in ("homeTeam", "awayTeam"):
        team = game[side]
        for p in team.get("players", []):
            stats = {k: p.get("statistics", {}).get(k) for k in BOX_STATS if p.get("statistics", {}).get(k) is not None}
            stats.update(extra.get(str(p["personId"]), {}))
            players.append({"player_id": str(p["personId"]), "name": p.get("name"), "team": team["teamTricode"],
                            "number": str(p.get("jerseyNum", "")).strip(), "starter": p.get("starter") == "1",
                            "stats": {"source": "nba.com live boxscore (game to date)", **stats}})
    hi, lo = max(start, end), min(start, end)
    actions = []
    for a in pbp["game"]["actions"]:
        if a.get("period") != period:
            continue
        c = clock_s(a["clock"])
        if lo - 2 <= c <= hi + 2:
            actions.append({k: a.get(k) for k in ("actionNumber", "clock", "period", "teamTricode", "personId", "playerName",
                                                  "actionType", "subType", "description", "shotDistance", "shotResult",
                                                  "scoreHome", "scoreAway", "x", "y", "possession")}
                           | {"clock_s": c, "team": a.get("teamTricode"), "player_id": str(a.get("personId") or "")})
    teams = {t: game[t]["teamTricode"] for t in ("homeTeam", "awayTeam")}
    return {
        "source": "nba.com liveData boxscore + playbyplay",
        "game": {"game_id": game["gameId"], "home": teams["homeTeam"], "away": teams["awayTeam"],
                 "date": game.get("gameTimeUTC")},
        "period": period, "clock_window_s": [hi, lo],
        "players": [p for p in players if p["number"]],
        "actions": actions,
        "team_stats": {game[t]["teamTricode"]: {k: game[t].get("statistics", {}).get(k) for k in BOX_STATS}
                       for t in ("homeTeam", "awayTeam")},
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--game-id", required=True)
    p.add_argument("--period", type=int, required=True)
    p.add_argument("--clock-from", required=True, help="game clock at the clip start, e.g. 1:52")
    p.add_argument("--clock-to", required=True, help="game clock at the clip end, e.g. 1:30")
    p.add_argument("--extra", help="JSON {personId: {stat: value}} of extra official numbers")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    extra = json.load(open(a.extra)) if a.extra else {}
    doc = build(fetch("boxscore", a.game_id), fetch("playbyplay", a.game_id), a.period,
                clock_s(a.clock_from), clock_s(a.clock_to), extra)
    json.dump(doc, open(a.out, "w"), indent=1, ensure_ascii=False)
    print(f"{a.out}: {len(doc['players'])} players, {len(doc['actions'])} actions in window", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
