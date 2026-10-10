"""Lambda entry for the Step Functions pipeline: {"stage": ..., "run_id": ..., ["video_key", "task_token"]}.

Artifacts live under s3://$ARTIFACT_BUCKET/runs/<run_id>/ (PLAN.md section 4). Each invocation
syncs that prefix to /tmp, runs one stage and uploads what changed, so any stage can be re-run.
"""
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import boto3

BUCKET = os.environ.get("ARTIFACT_BUCKET", "")
SKIP_DOWNLOAD = ("frames/", "debug.mp4", "final.mp4", "poster.jpg")  # outputs no stage reads back
STAGES = ("segments", "track", "court", "identify", "events", "data_join", "metrics", "storyboard", "voice", "render",
          "publish")
s3 = boto3.client("s3")


def _status(prefix: str, **fields) -> None:
    key = prefix + "status.json"
    try:
        doc = json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except s3.exceptions.NoSuchKey:
        doc = {"history": []}
    if fields.get("state") != "waiting":
        doc["message"] = fields.get("message")
    if fields.get("state") == "running":
        doc["error"] = None
    doc.update(fields, updated_at=datetime.now(timezone.utc).isoformat())
    doc["history"] = (doc.get("history", []) + [{k: fields[k] for k in ("stage", "state") if k in fields}])[-50:]
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(doc).encode(), ContentType="application/json")


def _sync_down(prefix: str, run_dir: Path) -> None:
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            rel = obj["Key"][len(prefix):]
            if rel and not rel.startswith(SKIP_DOWNLOAD) and rel != "status.json":
                (run_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                s3.download_file(BUCKET, obj["Key"], str(run_dir / rel))


def _sync_up(prefix: str, run_dir: Path, since: float) -> None:
    types = {".json": "application/json", ".mp4": "video/mp4", ".jpg": "image/jpeg",
             ".vtt": "text/vtt; charset=utf-8", ".mp3": "audio/mpeg"}
    for path in run_dir.rglob("*"):
        if path.is_file() and path.stat().st_mtime >= since and not path.name.endswith("_raw.mp4"):
            s3.upload_file(str(path), BUCKET, prefix + str(path.relative_to(run_dir)),
                           ExtraArgs={"ContentType": types.get(path.suffix, "application/octet-stream")})


def _keyframes(run_dir: Path, every_s: float = 4.0) -> list[int]:
    """JPEG frames for clicking court points: each segment start plus one every few seconds."""
    import cv2
    meta = json.loads((run_dir / "meta.json").read_text())
    segs = json.loads((run_dir / "segments.json").read_text())["segments"]
    wanted = sorted({s["start_frame"] for s in segs if s["type"] == "live_wide"} |
                    set(range(0, meta["frames"], int(every_s * meta["fps"]))))
    (run_dir / "frames").mkdir(exist_ok=True)
    cap = cv2.VideoCapture(str(run_dir / "normalized.mp4"))
    for f in wanted:
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = cap.read()
        if ok:
            cv2.imwrite(str(run_dir / "frames" / f"f{f:04d}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    cap.release()
    (run_dir / "frames" / "index.json").write_text(json.dumps({"frames": wanted, "width": meta["width"],
                                                               "height": meta["height"]}))
    return wanted


def main(event: dict, _context=None) -> dict:
    import importlib
    run_id, stage = str(uuid.UUID(event["run_id"])), event["stage"]
    prefix = f"runs/{run_id}/"
    if stage == "await_court_points":  # Step Functions waits here until the API sends the token back
        s3.put_object(Bucket=BUCKET, Key=prefix + "task_token.json",
                      Body=json.dumps({"token": event["task_token"]}).encode())
        _status(prefix, stage=stage, state="waiting", message="Click court landmarks on a keyframe to continue.")
        return {"run_id": run_id}
    root = Path("/tmp/runs")
    shutil.rmtree(root, ignore_errors=True)  # warm Lambdas keep /tmp; never mix runs
    run_dir = root / run_id
    run_dir.mkdir(parents=True)
    _status(prefix, stage=stage, state="running")
    began = time.time()
    try:
        _sync_down(prefix, run_dir)
        if stage == "normalize":
            from services.worker import normalize
            video = run_dir / "source.mp4"
            s3.download_file(BUCKET, event["video_key"], str(video))
            request = json.loads((run_dir / "request.json").read_text()) if (run_dir / "request.json").exists() else {}
            normalize.run(video, run_dir, request.get("drawTeam"))
            video.unlink()
        elif stage == "review_render":
            from services.worker import debug_render
            debug_render.run(run_dir)
        elif stage in STAGES:
            importlib.import_module(f"services.worker.{stage}").run(run_dir)
            if stage == "track":
                _keyframes(run_dir)
        else:
            raise ValueError(f"Unknown stage {stage}")
        _sync_up(prefix, run_dir, began)
    except Exception as error:
        _status(prefix, stage=stage, state="failed", error=f"{type(error).__name__}: {error}"[:500])
        raise
    done = "completed" if stage == "publish" else "done"
    _status(prefix, stage=stage, state=done, seconds=round(time.time() - began, 1))
    return {"run_id": run_id, "stage": stage, "seconds": round(time.time() - began, 1)}
