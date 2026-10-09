"""Local UI/API development server. MOCK ONLY, no AWS access or vision execution."""
import json
import os
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

FRONTEND = Path(__file__).resolve().parents[1] / "frontend" / "dist"
MOCK_ANALYSIS = {
    "summary": "LOCAL MOCK ONLY: Video was not analyzed.",
    "commentary": "LOCAL MOCK ONLY: No tactical claims or overlays generated.",
    "overlays": [],
}

def as_uuid(value):
    return str(uuid.UUID(value))

def json_reply(handler, status, data):
    body = json.dumps(data).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND), **kwargs)

    def do_GET(self):
        if urlparse(self.path).path == "/api/health":
            return json_reply(self, 200, {"status": "ok", "mode": "mock"})
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or size > 550 * 1024 * 1024:
                return json_reply(self, 413, {"error": "Local request too large"})
            if path.startswith("/mock-upload/"):
                # Acknowledge an upload without writing file bytes to disk.
                remaining = size
                while remaining:
                    data = self.rfile.read(min(65536, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if size > 100_000:
                return json_reply(self, 413, {"error": "JSON request too large"})
            payload = json.loads(self.rfile.read(size) or b"{}")
            if path == "/api/upload-url":
                job = as_uuid(payload["jobId"])
                kind = payload["kind"]
                if kind not in ("video", "data"):
                    raise ValueError("invalid kind")
                filename = Path(payload.get("filename", "")).name
                if not filename or "/" in filename:
                    raise ValueError("invalid filename")
                return json_reply(self, 200, {
                    "jobId": job, "key": f"input/{job}/{kind}/{filename}",
                    "url": f"http://127.0.0.1:{self.server.server_port}/mock-upload/{job}/{kind}",
                    "fields": {}, "mode": "local-mock",
                })
            if path == "/api/analyze":
                job = as_uuid(payload["jobId"])
                for kind, name in (("video", "videoKey"), ("data", "dataKey")):
                    if not payload[name].startswith(f"input/{job}/{kind}/"):
                        raise ValueError(f"{name} does not match job")
                return json_reply(self, 200, {
                    "jobId": job, "status": "mock-only", "analysis": MOCK_ANALYSIS,
                    "analysisS3Uri": None, "note": "LOCAL MOCK: No upload persisted and no video processed.",
                })
            return json_reply(self, 404, {"error": "Not found"})
        except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
            return json_reply(self, 400, {"error": str(exc)})

if __name__ == "__main__":
    port = int(os.environ.get("LOCAL_PORT", "8000"))
    print(f"Local MOCK UI: http://127.0.0.1:{port} (no model/AgentCore calls)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
