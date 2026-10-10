import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data_extraction"))
from stats_csv_to_official import convert  # noqa: E402


class StatsCsvTest(unittest.TestCase):
    def test_row_becomes_official_player(self):
        row = {"PlayerID": "1631108", "球员": "马克斯克里斯蒂", "球队": "Dallas Mavericks", "GP": "70", "MP": "25.0",
               "PG_整体引力_OVERALL_GRAV": "3.5", "WI_总胜率影响力_TOT_LVG": "", "SD_防守压力_AVGDEFENDERPRESSURESCORE": "0.8"}
        p = convert([row], {"1631108": "00"})["players"][0]
        self.assertEqual((p["team"], p["number"], p["name"]), ("DAL", "00", "Max Christie"))
        self.assertEqual(p["stats"]["gravity.OVERALL_GRAV"], 3.5)
        self.assertEqual(p["stats"]["shot_difficulty.AVGDEFENDERPRESSURESCORE"], 0.8)
        self.assertNotIn("win_impact.TOT_LVG", p["stats"])  # blank cells are not invented


if __name__ == "__main__":
    unittest.main()
