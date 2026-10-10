"""Convert the organizers' advanced-stats CSV into the official_data.json the worker joins (stage 7).

python data_extraction/stats_csv_to_official.py stats/nba_win_impact_DAL_HOU_2025-26.csv out.json --number DAL:1631108=00
Jersey numbers come from services/worker/data/nba/rosters_2026.json by player id; --number overrides
(e.g. a number read on the clip). Players with no known number are kept but cannot be matched to a track.
"""
import argparse
import csv
import json
from pathlib import Path

ROSTERS = Path(__file__).resolve().parent.parent / "services/worker/data/nba/rosters_2026.json"
TEAMS = {"Dallas Mavericks": "DAL", "Houston Rockets": "HOU"}
# CSV names are Chinese; English names for players missing from the 2026 roster file
ENGLISH = {"1628963": "Marvin Bagley III", "1629006": "Josh Okogie", "1630314": "Brandon Williams",
           "1642948": "Ryan Nembhard", "202691": "Klay Thompson", "203114": "Khris Middleton"}
GROUPS = {"SD": "shot_difficulty", "PG": "gravity", "WI": "win_impact"}


def convert(rows: list[dict], numbers: dict[str, str]) -> dict:
    rosters = json.loads(ROSTERS.read_text())["teams"]
    roster = {p["player_id"]: p for t in TEAMS.values() for p in rosters.get(t, [])}
    players = []
    for row in rows:
        pid = row["PlayerID"].strip()
        stats = {"GP": row.get("GP"), "MP": row.get("MP")}
        for col, value in row.items():
            prefix, _, rest = col.partition("_")
            if prefix in GROUPS and value not in (None, ""):
                # "SD_预期命中率_AVGSHOTQUALITY" -> "AVGSHOTQUALITY" (the official field name)
                stats[f"{GROUPS[prefix]}.{rest.split('_', 1)[1]}"] = float(value)
        known = roster.get(pid, {})
        players.append({"player_id": pid, "name": known.get("name") or ENGLISH.get(pid) or row["球员"], "name_zh": row["球员"],
                        "team": TEAMS.get(row["球队"], row["球队"]), "number": numbers.get(pid, known.get("number")),
                        "stats": stats})
    return {"source": "NBA.com advanced stats 2025-26 (organizer CSV: shot difficulty, gravity, win impact)",
            "season": "2025-26", "players": players}


def game_from_log(rows: list[dict], game_id: str) -> dict:
    """Team box scores of one game from the game log ("投篮命中_FGM" -> "FGM")."""
    rows = [r for r in rows if r["GameId"] == game_id]
    if not rows:
        raise SystemExit(f"game {game_id} not in game log")
    home = next((r for r in rows if r["主客"].endswith("Home")), rows[0])
    team_stats = {r["缩写"]: {"PTS": int(r["球队得分"]), **{c.rsplit("_", 1)[1]: float(v) for c, v in r.items()
                                                       if "_" in c and c[:1] not in "球对" and v not in ("", None)}}
                  for r in rows}
    return {"game": {"game_id": game_id, "date": home["日期"][:10], "home": home["缩写"], "away": home["对手缩写"],
                     "final": {home["缩写"]: int(home["球队得分"]), home["对手缩写"]: int(home["对手得分"])}},
            "team_stats": team_stats}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--number", action="append", default=[], help="TEAM:PLAYER_ID=NUMBER override")
    p.add_argument("--gamelog", type=Path, help="team game-log CSV; with --game-id adds that game's team box scores")
    p.add_argument("--game-id")
    a = p.parse_args()
    numbers = {o.split(":", 1)[1].split("=")[0]: o.split("=", 1)[1] for o in a.number}
    with a.csv.open(encoding="utf-8-sig") as f:
        doc = convert(list(csv.DictReader(f)), numbers)
    if a.gamelog and a.game_id:
        with a.gamelog.open(encoding="utf-8-sig") as f:
            doc.update(game_from_log(list(csv.DictReader(f)), a.game_id))
    a.out.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    print(f"{len(doc['players'])} players, {sum(p['number'] is not None for p in doc['players'])} with numbers -> {a.out}")


if __name__ == "__main__":
    main()
