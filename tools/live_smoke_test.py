#!/usr/bin/env python3
"""Public CloudFront smoke checks; optional single synthetic upload + real AgentCore call.

Default: GET homepage + /api/health (no AWS credentials/costly model requests).
--invoke-agent: upload ONE tiny synthetic clip + JSON, call actual AgentCore once.
This is NOT an evaluation of video understanding, player tracking, or tactics.
"""
import argparse
import json
import mimetypes
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

TIMEOUT = 45

def request_json(url, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json"} if body is not None else {},
        method="POST" if body is not None else "GET"
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read(1_000_000)
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{url} did not return JSON. CloudFront may be serving HTML "
            "on an API error; inspect the API origin and Lambda logs."
        ) from exc

def multipart_upload(post, filename, content_type, data):
    fields = dict(post["fields"])
    boundary = "CourtVisionSmoke-" + uuid.uuid4().hex
    buf = bytearray()
    for key, value in fields.items():
        buf += f"--{boundary}\r\n".encode()
        buf += (f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n").encode()
    buf += f"--{boundary}\r\n".encode()
    buf += (f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n").encode()
    buf += data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        post["url"], data=bytes(buf),
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"Unexpected upload HTTP status {resp.status}")
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace")
        raise RuntimeError(f"S3 upload rejected (HTTP {exc.code}): {detail}") from exc

def synthetic_clip(path):
    try:
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:r=10:d=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)
        ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=30)
    except FileNotFoundError as exc:
        raise RuntimeError("Install ffmpeg to run --invoke-agent test.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"ffmpeg could not create synthetic clip: {exc.stderr.decode(errors='replace')[:300]}") from exc

def run(url, invoke_agent=False):
    base = url.rstrip("/")
    if not base.startswith("https://") or "cloudfront.net" not in base.split("/")[2]:
        raise ValueError("Supply the actual public HTTPS CloudFront URL from CDK outputs.")
    with urllib.request.urlopen(base + "/", timeout=TIMEOUT) as r:
        html = r.read(200_000).decode("utf-8", errors="replace")
        if r.status != 200 or "<html" not in html.lower():
            raise RuntimeError("CloudFront did not serve an HTML home page")
    print("PASS: CloudFront homepage responds with HTML", flush=True)
    health = request_json(base + "/api/health")
    if health.get("status") != "ok":
        raise RuntimeError("Backend health did not return status=ok: " + repr(health))
    print("PASS: /api/health ->", json.dumps(health), flush=True)
    if not invoke_agent:
        print("NOT TESTED: S3 uploads / AgentCore. Add --invoke-agent for one synthetic, billable test.")
        return

    with tempfile.TemporaryDirectory() as tmp:
        video_path = Path(tmp) / "synthetic-smoke.mp4"
        synthetic_clip(video_path)
        video_bytes = video_path.read_bytes()
    json_bytes = json.dumps({
        "source": "synthetic-smoke-test",
        "note": "No NBA event, official statistics or real tracking.",
        "metric": None,
    }).encode("utf-8")
    job = str(uuid.uuid4())
    for kind, name, mime, content in (
        ("video", "synthetic-smoke.mp4", "video/mp4", video_bytes),
        ("data", "synthetic-smoke.json", "application/json", json_bytes),
    ):
        post = request_json(base + "/api/upload-url", {
            "jobId": job, "kind": kind, "filename": name,
        })
        if not post.get("url") or not post.get("fields") or not post.get("key"):
            raise RuntimeError("Invalid presigned upload response: " + repr(post))
        multipart_upload(post, name, mime, content)
        if kind == "video":
            video_key = post["key"]
        else:
            data_key = post["key"]
        print(f"PASS: uploaded synthetic {kind} to S3 using temporary presigned POST", flush=True)

    result = request_json(base + "/api/analyze", {
        "jobId": job, "videoKey": video_key, "dataKey": data_key,
    })
    if result.get("status") != "analysis-ready":
        raise RuntimeError("Unexpected AgentCore analysis status: " + repr(result))
    if result.get("analysis", {}).get("overlays") != []:
        raise RuntimeError("Agent returned unexpected overlays for an unprocessed video")
    print("PASS: Lambda -> live AgentCore Harness -> result artifact", flush=True)
    print("NOTE: AgentCore only acknowledges structured JSON; this does not prove real video understanding.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True, help="https://dxxxxxxxx.cloudfront.net")
    parser.add_argument("--invoke-agent", action="store_true",
                        help="Opt into one real, potentially billable AgentCore invocation and 2 tiny S3 uploads")
    args = parser.parse_args()
    try:
        run(args.url, args.invoke_agent)
    except Exception as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)
