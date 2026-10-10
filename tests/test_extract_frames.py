import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.video_pipeline.extract_frames import extract


class VideoExtractionTests(unittest.TestCase):
    def test_invalid_fps(self):
        with self.assertRaises(ValueError):
            extract(Path("video.mp4"), Path("out"), 0)

    def test_missing_video(self):
        with self.assertRaises(ValueError):
            extract(Path("missing.mp4"), Path("out"))

    @patch("services.video_pipeline.extract_frames.shutil.which", return_value="/usr/bin/tool")
    @patch("services.video_pipeline.extract_frames.run")
    def test_manifest_has_provenance_without_fake_tactics(self, run, _which):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "input.mp4"
            source.write_bytes(b"fake placeholder")
            def side_effect(args):
                if args[0] == "ffprobe":
                    return json.dumps({"streams":[{"width":1280,"height":720,"r_frame_rate":"30/1"}],
                                       "format":{"duration":"2.0"}})
                if args[0] == "ffmpeg":
                    frames = root / "out" / "frames"
                    (frames / "frame_00001.jpg").write_bytes(b"jpg")
                    (frames / "frame_00002.jpg").write_bytes(b"jpg")
                return ""
            run.side_effect = side_effect
            manifest_path = extract(source, root / "out", 1.0)
            data = json.loads(manifest_path.read_text())
            self.assertEqual(len(data["frames"]), 2)
            self.assertEqual(data["frames"][1]["timestamp_seconds"], 1.0)
            self.assertEqual(data["vision_status"], "not_analyzed")
            self.assertNotIn("tactical_analysis", data)


if __name__ == "__main__":
    unittest.main()
