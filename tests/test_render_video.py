import unittest
from services.video_pipeline.render_video import active_annotations, _safe_text


class RenderTimelineTests(unittest.TestCase):
    def test_timeline_boundaries(self):
        payload = {
            "overlays": [{"start_time": 2, "end_time": 4, "label": "screen"}],
            "commentary": [{"timestamp_seconds": 2, "text": "Demo annotation"}],
        }
        self.assertEqual(active_annotations(payload, 1)[0], [])
        self.assertEqual(active_annotations(payload, 3)[0][0]["label"], "screen")
        self.assertEqual(active_annotations(payload, 4)[0], [])
        self.assertEqual(active_annotations(payload, 3)[1], ["Demo annotation"])

    def test_invalid_annotation_does_not_crash(self):
        self.assertEqual(active_annotations({"overlays":[{"start_time":"bad","end_time":2}]}, 1), ([], []))

    def test_text_sanitization(self):
        self.assertEqual(_safe_text("hello\nworld"), "hello world")


if __name__ == "__main__":
    unittest.main()
