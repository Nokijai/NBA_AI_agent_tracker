import unittest

import numpy as np

try:
    import cv2  # noqa: F401
    import scipy  # noqa: F401
except ImportError:  # worker deps are optional for the API-only checks
    cv2 = None


@unittest.skipIf(cv2 is None, "opencv/scipy not installed (pip install -r services/worker/requirements.txt)")
class WorkerVisionTests(unittest.TestCase):
    def test_flash_is_not_a_cut_but_a_scene_change_is(self):
        from services.worker.segments import find_cuts
        green = np.zeros((90, 160, 3), np.uint8); green[:] = (40, 160, 40)
        red = np.zeros((90, 160, 3), np.uint8); red[:] = (40, 40, 200)
        flash = np.full((90, 160, 3), 255, np.uint8)
        frames = [green] * 20 + [flash] + [green] * 20 + [red] * 20
        self.assertEqual(find_cuts(frames), [41])

    def test_tracker_keeps_ids_and_blocks_cross_team_swap(self):
        from services.worker.track import Tracker
        tracker = Tracker()
        white, navy = np.array([230, 128, 128.0]), np.array([40, 128, 118.0])
        for f in range(20):
            # Two players cross: white moves right, navy moves left, same row.
            a = [100 + f * 10, 100, 140 + f * 10, 200]
            b = [300 - f * 10, 100, 340 - f * 10, 200]
            tracker.step(f, [{"bbox": a, "conf": 0.9, "lab": white}, {"bbox": b, "conf": 0.9, "lab": navy}], np.eye(3), False)
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 2)
        for t in tracks:  # each track stays on one side of its motion: no swap at the crossing
            xs = [fr["bbox"][0] for fr in t["frames"]]
            self.assertTrue(all(np.diff(xs) > 0) or all(np.diff(xs) < 0), xs)

    def test_court_homography_and_propagation(self):
        from services.worker.court import LANDMARKS, anchor_homography, propagate, to_court
        names = ["lane_ft_R_far", "lane_ft_R_near", "lane_baseline_R_far", "lane_baseline_R_near", "corner_R_far"]
        true = np.array([[10, 0, 500], [0, 10, 300], [0, 0, 1.0]])  # court ft -> image px
        px = lambda xy: (true @ [xy[0], xy[1], 1])[:2] / (true @ [xy[0], xy[1], 1])[2]
        H, err = anchor_homography([{"name": n, "px": px(LANDMARKS[n]).tolist()} for n in names])
        self.assertLess(err, 1e-3)
        # Camera pans 50 px right at frame 1: the same court point appears 50 px further right.
        pan = np.array([[1, 0, 50], [0, 1, 0], [0, 0, 1.0]])
        chain = propagate(0, H, [np.eye(3), pan], 0, 1)
        moved = px(LANDMARKS["lane_ft_R_far"]) + [50, 0]
        np.testing.assert_allclose(to_court(chain[1], [moved])[0], LANDMARKS["lane_ft_R_far"], atol=1e-3)

    def test_ocr_parsing_and_vote(self):
        from services.worker.identify import parse_ocr, vote
        numbers, words = parse_ocr([
            {"Type": "WORD", "DetectedText": "I3", "Confidence": 95},   # I misread as 1
            {"Type": "WORD", "DetectedText": "00", "Confidence": 90},
            {"Type": "WORD", "DetectedText": "07", "Confidence": 90},   # leading zero: not a jersey
            {"Type": "WORD", "DetectedText": "SENGUN", "Confidence": 99},
            {"Type": "LINE", "DetectedText": "13", "Confidence": 99},
        ])
        self.assertEqual([n for n, _ in numbers], ["13", "00"])
        self.assertEqual(words, [("SENGUN", 0.99)])
        self.assertEqual(vote([("13", 0.9), ("13", 0.8), ("8", 0.8)], {"13", "32"})[0], "13")
        self.assertIsNone(vote([("13", 0.5)], None)[0])  # one weak reading is not enough

    def test_split_points_need_two_consistent_readings(self):
        from services.worker.identify import split_points
        reads = [(10, "10", 0.8), (40, "10", 0.8), (70, "8", 0.8), (100, "7", 0.8), (130, "7", 0.8)]
        overlap = {f: 0.0 for f in range(200)}
        overlap[85] = 0.6  # the two players overlapped here
        self.assertEqual(split_points(reads, overlap), [85])
        self.assertEqual(split_points([(10, "10", 0.8), (40, "8", 0.8), (70, "10", 0.8)], overlap), [])

    def test_stitch_links_continuing_fragments_only(self):
        from services.worker.identify import stitch
        piece = lambda tid, team, num, a, b, sxy, exy: {"tid": tid, "team": team, "number": num, "start_f": a,
                                                        "end_f": b, "start_xy": sxy, "end_xy": exy}
        groups = stitch([piece(1, "HOU", "7", 0, 100, (0, 0), (10, 0)),
                         piece(2, "HOU", None, 110, 200, (11, 0), (20, 0)),   # continues 1
                         piece(3, "DAL", None, 110, 200, (11, 1), (20, 1)),   # other team
                         piece(4, "HOU", "10", 205, 300, (40, 0), (45, 0))],  # too far to continue 2
                        fps=30)
        self.assertEqual(groups[2], groups[1])
        self.assertNotEqual(groups[3], groups[1])
        self.assertNotEqual(groups[4], groups[1])

    def test_weighted_kmeans_separates_jerseys(self):
        from services.worker.identify import weighted_kmeans
        x = np.array([[230, 128, 128], [225, 130, 126], [40, 128, 118], [45, 127, 119], [120, 128, 128.0]])
        labels = weighted_kmeans(x, np.ones(5), 3)
        self.assertEqual(labels[0], labels[1])
        self.assertEqual(labels[2], labels[3])
        self.assertEqual(len({labels[0], labels[2], labels[4]}), 3)

    def test_fill_names_from_saved_roster_keeps_given_names(self):
        from services.worker.identify import fill_names
        roster = {"teams": [{"abbr": "HOU", "players": [{"number": "1"}, {"number": "7", "name": "Typed"}, {"number": "99"}]}]}
        fill_names(roster)
        p = roster["teams"][0]["players"]
        self.assertEqual(p[0]["name"], "Amen Thompson")
        self.assertEqual(p[1]["name"], "Typed")
        self.assertNotIn("name", p[2])


if __name__ == "__main__":
    unittest.main()
