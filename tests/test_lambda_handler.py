"""Test actual Lambda handler logic with fake AWS SDK clients, no credentials.

This is *not* a real AgentCore or AWS integration test.
"""
import importlib.util
import io
import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HANDLER_FILE = ROOT / "agent" / "api" / "handler.py"
JOB_ID = "1f62f2fa-4cf6-427f-aadc-1e5a9cfcf2e5"


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.presigned = []

    def generate_presigned_post(self, **kwargs):
        self.presigned.append(kwargs)
        return {"url": "https://mock-s3.invalid/", "fields": {"key": kwargs["Key"]}}

    def head_object(self, **kwargs):
        key = kwargs["Key"]
        return {"ContentLength": len(self.objects[key])}

    def get_object(self, **kwargs):
        return {"Body": io.BytesIO(self.objects[kwargs["Key"]])}

    def put_object(self, **kwargs):
        self.objects[kwargs["Key"]] = kwargs["Body"]


class FakeAgent:
    def __init__(self):
        self.calls = []

    def invoke_harness(self, **kwargs):
        self.calls.append(kwargs)
        safe = {
            "summary": "Structured input received; values are preserved as provided.",
            "commentary": "No tactical interpretation is available because metric definitions and video-frame alignment have not been configured.",
            "overlays": [],
        }
        return {"stream": [
            {"contentBlockDelta": {"delta": {"text": json.dumps(safe)}}}
        ]}


class LambdaHandlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake_s3 = FakeS3()
        cls.fake_agent = FakeAgent()
        fake_boto = types.SimpleNamespace(client=lambda service, **kw: (
            cls.fake_s3 if service == "s3" else cls.fake_agent
        ))
        spec = importlib.util.spec_from_file_location("team36_lambda_handler", HANDLER_FILE)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {
            "UPLOAD_BUCKET": "mock-test-bucket",
            "HARNESS_ARN": "arn:aws:bedrock-agentcore:us-east-1:111111111111:harness/mock",
        }), patch.dict(sys.modules, {"boto3": fake_boto}):
            spec.loader.exec_module(module)
        cls.handler = module

    def call(self, path, body=None, method="POST"):
        event = {
            "path": path, "httpMethod": method,
            "body": json.dumps(body or {}),
            "isBase64Encoded": False,
        }
        result = self.handler.main(event, None)
        return result["statusCode"], json.loads(result["body"])

    def test_health(self):
        status, payload = self.call("/api/health", method="GET")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")

    def test_presigned_upload(self):
        status, data = self.call("/api/upload-url", {
            "jobId": JOB_ID, "kind": "video", "filename": "clip.mp4"
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["key"], f"input/{JOB_ID}/video/clip.mp4")
        self.assertEqual(data["url"], "https://mock-s3.invalid/")

    def test_structured_data_invokes_agent_and_saves_artifact(self):
        vkey = f"input/{JOB_ID}/video/clip.mp4"
        dkey = f"input/{JOB_ID}/data/official.json"
        self.fake_s3.objects[vkey] = b"simulated video"
        self.fake_s3.objects[dkey] = b'{"example": 42}'
        status, payload = self.call("/api/analyze", {
            "jobId": JOB_ID, "videoKey": vkey, "dataKey": dkey
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["status"], "analysis-ready")
        self.assertEqual(payload["analysis"]["overlays"], [])
        self.assertTrue(self.fake_agent.calls)
        out_key = f"output/{JOB_ID}/analysis.json"
        self.assertIn(out_key, self.fake_s3.objects)

    def test_mismatched_video_rejected(self):
        status, payload = self.call("/api/analyze", {
            "jobId": JOB_ID, "videoKey": "input/other/video/clip.mp4",
            "dataKey": "input/other/data/official.json"
        })
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
