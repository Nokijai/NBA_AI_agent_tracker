"""Build services/worker/data/nba/rosters_<start-year>.json (team -> jersey number -> full name) from official nba.com data.

Current season: team pages on www.nba.com (roster JSON embedded in __NEXT_DATA__) - works from any network.
Past seasons:   stats.nba.com/stats/commonteamroster (the only official per-season jersey source). It drops
                connections from some networks/clouds, so run this from a network that can reach it, then commit.
    python data_extraction/fetch_nba_rosters.py            # current season (team pages)
    python data_extraction/fetch_nba_rosters.py 2024 2025  # past seasons (start years) via stats.nba.com
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

OUT = Path(__file__).resolve().parent.parent / "services" / "worker" / "data" / "nba"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
TEAM_IDS = range(1610612737, 1610612767)
ABBR: dict[int, str] = {}  # filled from team pages
YEAR = [0]


def page(url: str) -> dict:
    for attempt in range(3):
        try:
            html = urlopen(Request(url, headers={"User-Agent": UA}), timeout=30).read().decode()
            return json.loads(NEXT.search(html).group(1))["props"]["pageProps"]
        except Exception:
            time.sleep(2 * (attempt + 1))
    return {}


def season_from_stats(year: int) -> list[tuple]:
    def team(tid):
        u = f"https://stats.nba.com/stats/commonteamroster?LeagueID=00&Season={year}-{(year + 1) % 100:02d}&TeamID={tid}"
        req = Request(u, headers={"User-Agent": UA, "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com"})
        rs = json.loads(urlopen(req, timeout=30).read())["resultSets"][0]
        h = rs["headers"]
        return [(ABBR[tid], (r[h.index("NUM")] or "").strip(), r[h.index("PLAYER_ID")], r[h.index("PLAYER")]) for r in rs["rowSet"]]
    with ThreadPoolExecutor(2) as ex:
        return [r for rs in ex.map(team, ABBR) for r in rs]


def season_from_team_pages() -> list[tuple]:
    def team(tid):
        t = page(f"https://www.nba.com/team/{tid}").get("team") or {}
        ABBR[tid] = t["info"]["TEAM_ABBREVIATION"]
        YEAR[0] = int(t["info"]["SEASON_YEAR"][:4])
        return [(ABBR[tid], (p["NUM"] or "").strip(), p["PLAYER_ID"], p["PLAYER"]) for p in t.get("roster", [])]
    with ThreadPoolExecutor(4) as ex:
        return [r for rs in ex.map(team, TEAM_IDS) for r in rs]


def write(year: int, rows: list[tuple], source: str) -> None:
    teams: dict[str, dict[str, dict]] = {}
    for abbr, num, pid, name in rows:
        if abbr and num and name:  # no number => nothing to join on
            teams.setdefault(abbr, {}).setdefault(num, {})[pid] = name
    doc = {"season": f"{year}-{(year + 1) % 100:02d}", "source": source, "fetched": date.today().isoformat(),
           "teams": {a: [{"number": n, "player_id": str(pid), "name": nm}
                         for n, ps in sorted(ns.items()) for pid, nm in ps.items()] for a, ns in sorted(teams.items())}}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"rosters_{year}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    print(doc["season"], len(doc["teams"]), "teams", sum(len(v) for v in doc["teams"].values()), "players")


if __name__ == "__main__":
    rows = season_from_team_pages()  # also fills ABBR, needed by the stats.nba.com path
    if sys.argv[1:]:
        for y in map(int, sys.argv[1:]):
            write(y, season_from_stats(y), "stats.nba.com commonteamroster")
    else:
        write(YEAR[0], rows, "www.nba.com team pages (current roster)")
