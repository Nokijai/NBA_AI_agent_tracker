"""Exercise mock frontend/backend HTTP with no AWS session.

This verifies upload-url -> mock POST -> analyze and explicitly checks
that output cannot be mistaken for real vision or AgentCore data.
"""
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from local_server import Handler


class LocalHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def post(self, path, value):
        request = Request(
            self.url + path,
            data=json.dumps(value).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            return json.load(response)

    def test_local_http_full_mock_flow(self):
        job = "1f62f2fa-4cf6-427f-aadc-1e5a9cfcf2e5"
        with urlopen(self.url + "/api/health", timeout=5) as r:
            health = json.load(r)
        self.assertEqual(health, {"status": "ok", "mode": "mock"})

        video = self.post("/api/upload-url", {
            "jobId": job, "kind": "video", "filename": "demo.mp4"
        })
        data = self.post("/api/upload-url", {
            "jobId": job, "kind": "data", "filename": "nba.csv"
        })
        self.assertEqual(video["mode"], "local-mock")
        self.assertTrue(video["key"].startswith("input/" + job + "/video/"))

        for upload in (video, data):
            req = Request(upload["url"], data=b"simulated multipart payload", method="POST")
            with urlopen(req, timeout=5) as r:
                self.assertEqual(r.status, 204)

        result = self.post("/api/analyze", {
            "jobId": job, "videoKey": video["key"], "dataKey": data["key"]
        })
        self.assertEqual(result["status"], "mock-only")
        self.assertIsNone(result["analysisS3Uri"])
        self.assertEqual(result["analysis"]["overlays"], [])
        self.assertIn("MOCK", result["analysis"]["summary"])

    def test_wrong_job_rejected(self):
        from urllib.error import HTTPError
        with self.assertRaises(HTTPError) as ex:
            self.post("/api/analyze", {
                "jobId": "1f62f2fa-4cf6-427f-aadc-1e5a9cfcf2e5",
                "videoKey": "input/other/video/clip.mp4",
                "dataKey": "input/other/data/stats.csv",
            })
        self.assertEqual(ex.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
