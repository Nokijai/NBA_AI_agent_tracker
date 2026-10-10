import json
import tempfile
import unittest
from pathlib import Path

try:
    import cv2  # noqa: F401
    import scipy  # noqa: F401
except ImportError:
    cv2 = None

ROOT = Path(__file__).resolve().parents[1]
L = lambda *texts: [{"DetectedText": t, "Confidence": 99} for t in texts]


@unittest.skipIf(cv2 is None, "worker deps not installed (pip install -r services/worker/requirements.txt)")
class StoryStagesTests(unittest.TestCase):
    def test_scorebug_parsing(self):
        from services.worker.events import parse_scorebug
        espn = parse_scorebug(L("ESPN", "DAL 103", "HOU 107", "4TH", "11", "1:42", "BONUS"))
        self.assertEqual((espn["period"], espn["clock_s"], espn["shot_clock"]), ("4TH", 102, 11))
        self.assertEqual([s["team"] for s in espn["scores"]], ["DAL", "HOU"])
        logo = parse_scorebug(L("60", "7:30", "63", "3RD", "4.5"))
        self.assertEqual((logo["clock_s"], logo["shot_clock"]), (450, 4.5))
        self.assertEqual(sorted(s["score"] for s in logo["scores"]), [60, 63])
        final_minute = parse_scorebug(L("DAL 98", "HOU 99", "4TH", "34.2", "7"))
        self.assertEqual((final_minute["clock_s"], final_minute["shot_clock"]), (34.2, 7))

    def test_clock_alignment_and_scores(self):
        from services.worker.events import clock_samples, score_changes, video_time_for_clock
        bugs = [{"t": t, "clock_s": 112 - t, "scores": [{"team": "DAL", "score": 103}, {"team": "HOU", "score": 107}]}
                for t in range(10)]
        bugs[4]["clock_s"] = 999  # OCR outlier
        bugs[8]["scores"][0]["score"] = bugs[9]["scores"][0]["score"] = 105
        samples = clock_samples(bugs)
        self.assertNotIn((4, 999), samples)
        self.assertEqual(video_time_for_clock(samples, 109.5), 2.5)
        changes = score_changes(bugs)
        self.assertEqual([(c["t"], c["team"], c["points"]) for c in changes], [(8, "DAL", 2)])

    def test_possession_owner_ignores_one_misattributed_action(self):
        from services.worker.metrics import possession_owner
        events = {"events": [{"t": 2, "type": "pass", "actor": "HOU#1", "confidence": .7},
                             {"t": 5, "type": "drive", "actor": "DAL#3", "confidence": .7},  # VLM mistake
                             {"t": 8, "type": "shot", "actor": "HOU#10", "confidence": .9}],
                  "score_changes": [{"t": 10, "team": "HOU", "points": 2}], "ball_holders": []}
        owner = possession_owner(events, 10, 120, "HOU", ["DAL", "HOU"])
        self.assertEqual(owner[60], "HOU")
        self.assertEqual(owner[115], "DAL")  # after a Houston basket Dallas has the ball

    def test_storyboard_validator_and_scrub(self):
        from services.worker.storyboard import scrub, validate
        fact = {"clip": {"duration_s": 20.0}, "players": [{"label": "HOU#10", "number": "10"}],
                "video_metrics": {"key_moments": [{"shot_distance_ft": 10.3}]}}
        beat = lambda s, e, text, **kw: {"start": s, "end": e, "headline": "", "commentary": text, **kw}
        good = {"beats": [beat(0, 5, "Houston's #10 attacks."), beat(5, 10, "He scores from 10.3 feet."),
                          beat(10, 15, "Dallas reacts.")], "summary": []}
        self.assertEqual(validate(good, fact), [])
        bad = {"beats": [beat(0, 5, "He shoots 47 percent.", focus=["DAL#99"]), beat(5, 10, "Fine."), beat(10, 15, "Ok.")],
               "summary": ["A 62% look."]}
        errors = validate(bad, fact)
        self.assertTrue(any("47" in e for e in errors) and any("DAL#99" in e for e in errors) and any("62" in e for e in errors))
        cleaned = scrub(bad, fact)
        self.assertEqual(cleaned["beats"][0]["commentary"], "")
        self.assertEqual(cleaned["summary"], [])
        long = {"beats": [beat(0, 3, "One two three four five six seven eight nine ten."),
                          beat(3, 6, "Fine."), beat(6, 9, "Fine.")], "summary": []}
        self.assertTrue(any("commentary" in e for e in validate(long, fact)))
        self.assertEqual(validate(scrub(long, fact), fact), [])

    def test_captions(self):
        from services.worker.voice import captions
        vtt = captions([{"start": 1.0, "end": 4.0, "commentary": "Drive."}], [{"start": 1.2, "duration": 3.5}])
        self.assertIn("00:00:01.200 --> 00:00:04.700", vtt)
        self.assertTrue(vtt.startswith("WEBVTT"))

    def test_continuous_beats_and_voice_synced_cues(self):
        from services.worker.storyboard import validate
        from services.worker.voice import cues
        fact = {"clip": {"duration_s": 24.0}, "players": []}
        board = {"beats": [{"start": 3 * i, "end": 3 * i + 3, "commentary": "Ball swings."} for i in range(8)], "summary": []}
        self.assertEqual(validate(board, fact), [])  # 8 beats is fine for a 24 s clip, not just 3-6
        spoken = [{"start": 0.0, "duration": 3.9}, {"beat": 1, "duration": 0}]
        lines = cues([{"start": 0, "end": 3, "commentary": "A"}, {"start": 3, "end": 6, "commentary": ""}], spoken)
        self.assertEqual(lines, [(0.0, 3.9, "A")])  # runs past its beat while the voice is still talking

    def test_narration_mutes_broadcast_audio(self):
        from unittest import mock
        from services.worker import render
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(render.subprocess, "run") as run, \
                mock.patch.object(render, "has_audio", return_value=True):
            voice = Path(tmp) / "voice.mp3"
            voice.write_bytes(b"")
            render.mux_result(Path("raw.mp4"), Path("src.mp4"), voice, Path("out.mp4"), 10)
            cmd = run.call_args[0][0]
        self.assertNotIn("src.mp4", cmd)
        self.assertIn("[voice]", cmd)

    def test_extractor_output_joins_names_and_aligns_actions(self):
        import importlib.util
        from services.worker import data_join
        spec = importlib.util.spec_from_file_location("bp", ROOT / "data_extraction/build_possession.py")
        bp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bp)
        team = lambda code, pid, num, name: {"teamTricode": code, "statistics": {"points": 100},
                                             "players": [{"personId": pid, "name": name, "jerseyNum": num, "statistics": {"points": 12}}]}
        box = {"game": {"gameId": "0022500612", "homeTeam": team("HOU", 1, "1", "Amen Thompson"),
                        "awayTeam": team("DAL", 2, "32", "Cooper Flagg")}}
        pbp = {"game": {"actions": [{"period": 4, "clock": "PT01M45.00S", "teamTricode": "HOU", "personId": 1,
                                     "actionType": "2pt", "description": "Thompson layup"},
                                    {"period": 4, "clock": "PT05M00.00S", "actionType": "2pt"}]}}
        official = bp.build(box, pbp, 4, bp.clock_s("1:52"), bp.clock_s("1:30"), {"1": {"gravity": 61.2}})
        self.assertEqual(len(official["actions"]), 1)
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "official_data.json").write_text(json.dumps(official))
            (run / "events.json").write_text(json.dumps({"period": "4TH", "events": [],
                                                         "clock_samples": [{"t": t, "clock_s": 112 - t} for t in range(20)]}))
            (run / "identities.json").write_text(json.dumps({"tracks": {"5": {"role": "player", "team": "HOU", "number": "1"}}}))
            doc = data_join.run(run)
            ident = json.loads((run / "identities.json").read_text())["tracks"]["5"]
        self.assertEqual(ident["name"], "Amen Thompson")
        self.assertEqual(doc["actions_in_clip"][0]["video_t"], 7.0)
        self.assertEqual(doc["players_on_video"][0]["stats"]["gravity"], 61.2)

    def test_logo_scorebug_change_gets_team_from_home_away(self):
        from services.worker import data_join
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "official_data.json").write_text(json.dumps({"players": [], "game": {"home": "DAL", "away": "HOU"}}))
            (run / "events.json").write_text(json.dumps({"events": [], "clock_samples": [], "score_changes": [
                {"t": 20.0, "points": 3, "team": None, "slot": 1}]}))
            (run / "identities.json").write_text(json.dumps({"tracks": {}}))
            data_join.run(run)
            change = json.loads((run / "events.json").read_text())["score_changes"][0]
        self.assertEqual(change["team"], "DAL")

    def test_publish_matches_contract(self):
        from services.worker import publish
        schema = json.loads((ROOT / "packages/contracts/analysis.schema.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "1f62f2fa-4cf6-427f-aadc-1e5a9cfcf2e5"
            run.mkdir()
            (run / "storyboard.json").write_text(json.dumps({"title": "T", "summary": [], "beats": [
                {"start": 0, "end": 3, "headline": "H", "commentary": "C", "focus": ["HOU#1"], "overlays": ["name_tags"]}]}))
            (run / "events.json").write_text(json.dumps({"events": [{"t": 1, "type": "pass", "actor": "HOU#1", "confidence": .6,
                                                                       "source": "inferred_vlm", "description": "d"}],
                                                          "score_changes": [{"t": 2, "points": 2, "team": "HOU", "confidence": .95}]}))
            (run / "metrics.json").write_text(json.dumps({"summary": {}, "key_moments": []}))
            doc = publish.run(run)
        for key in schema["required"]:
            self.assertIn(key, doc)
        sources = schema["properties"]["events"]["items"]["properties"]["source"]["enum"]
        self.assertTrue(all(e["source"] in sources for e in doc["events"] + doc["commentary"]))
        self.assertFalse(doc["is_demo"])
        self.assertEqual(doc["events"][-1]["source"], "estimated")
        self.assertEqual(doc["events"][-1]["source_detail"], "scorebug_ocr")

    def test_unconfirmed_identity_has_no_name_or_official_stats_in_story(self):
        from services.worker.storyboard import facts
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            docs = {
                "meta.json": {"duration": 5},
                "identities.json": {"tracks": {"1": {"role": "player", "team": "HOU", "number": "1",
                                                     "name": "Unverified Name", "confirmed": False}}},
                "events.json": {"events": []},
                "metrics.json": {"series": [], "key_moments": [], "summary": {}},
                "possession_data.json": {"players_on_video": [{"team": "HOU", "number": "1",
                                                               "stats": {"gravity": 99}}]},
            }
            for name, doc in docs.items():
                (run / name).write_text(json.dumps(doc))
            player = facts(run)["players"][0]
        self.assertIsNone(player["name"])
        self.assertNotIn("official_stats", player)


if __name__ == "__main__":
    unittest.main()
