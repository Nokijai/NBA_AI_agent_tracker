"""Small API Gateway handler for private uploads and AgentCore analysis."""

import csv
import io
import json
import os
import re
import time
import uuid

import boto3


REGION = "us-east-1"
BUCKET = os.environ["UPLOAD_BUCKET"]
HARNESS_ARN = os.environ["HARNESS_ARN"]
STATE_MACHINE_ARN = os.environ.get("STATE_MACHINE_ARN", "")
RERUN_STAGES = ("normalize", "court", "identify", "review_render", "events", "storyboard", "render")
DRAW_TEAMS = ("Rockets", "Mavericks")
JOB_ROUTE = re.compile(r"/api/jobs(?:/([0-9a-fA-F-]{36})(?:/(court-points|rerun))?)?$")
SAFE_ANALYSIS = {
    "summary": "Structured input received; values are preserved as provided.",
    "commentary": (
        "No tactical interpretation is available because metric definitions "
        "and video-frame alignment have not been configured."
    ),
    "overlays": [],
}
s3 = boto3.client("s3", region_name=REGION)
agentcore = boto3.client("bedrock-agentcore", region_name=REGION)
sfn = boto3.client("stepfunctions", region_name=REGION)


def _response(status_code: int, payload: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64

        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def _upload_url(payload: dict) -> dict:
    job_id = str(uuid.UUID(payload["jobId"]))
    kind = payload.get("kind")
    filename = os.path.basename(payload.get("filename", ""))
    if kind == "video" and filename.lower().endswith(".mp4"):
        content_type = "video/mp4"
    elif kind == "data" and filename.lower().endswith((".json", ".csv")):
        content_type = "application/json" if filename.lower().endswith(".json") else "text/csv"
    else:
        raise ValueError("Choose an MP4 video and a JSON or CSV data file.")

    key = f"input/{job_id}/{kind}/{filename}"
    post = s3.generate_presigned_post(
        Bucket=BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, 500 * 1024 * 1024],
        ],
        ExpiresIn=900,
    )
    return {"jobId": job_id, "key": key, "contentType": content_type, **post}


def _data_summary(key: str) -> str:
    if not key.startswith("input/") or "/data/" not in key:
        raise ValueError("The data key must refer to a Team36 input upload.")
    metadata = s3.head_object(Bucket=BUCKET, Key=key)
    if metadata["ContentLength"] > 2 * 1024 * 1024:
        raise ValueError("For this first version, the data file must be 2 MB or smaller.")
    content = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode("utf-8-sig")
    if key.lower().endswith(".json"):
        parsed = json.loads(content)
        return json.dumps(parsed, ensure_ascii=False)[:20_000]
    rows = list(csv.DictReader(io.StringIO(content)))
    return json.dumps(rows[:50], ensure_ascii=False)[:20_000]


def _analyze(payload: dict) -> dict:
    job_id = str(uuid.UUID(payload["jobId"]))
    video_key = payload["videoKey"]
    data_key = payload["dataKey"]
    if not video_key.startswith(f"input/{job_id}/video/"):
        raise ValueError("The video key does not belong to this job.")
    if not data_key.startswith(f"input/{job_id}/data/"):
        raise ValueError("The data key does not belong to this job.")

    video_metadata = s3.head_object(Bucket=BUCKET, Key=video_key)
    data_text = _data_summary(data_key)
    prompt = (
        "You are a strict data formatter, not a basketball analyst. "
        "Do not explain, interpret, classify, compare, infer, or contextualize "
        "any values. Do not use basketball concepts, outside facts, thresholds, "
        "averages, identities, events, or tactics. The video is not "
        "frame-analyzed. Return exactly one valid JSON object without markdown "
        "with keys summary, commentary, overlays. Set summary exactly to "
        f"{json.dumps(SAFE_ANALYSIS['summary'])} and commentary exactly to "
        f"{json.dumps(SAFE_ANALYSIS['commentary'])}. Set overlays to []. "
        "Do not copy or explain the data. Data follows:\n"
        f"{data_text}"
    )
    response = agentcore.invoke_harness(
        harnessArn=HARNESS_ARN,
        runtimeSessionId=str(uuid.uuid4()),
        messages=[{"role": "user", "content": [{"text": prompt}]}],
    )
    text_parts = []
    for event in response["stream"]:
        delta = event.get("contentBlockDelta", {}).get("delta", {})
        if delta.get("text"):
            text_parts.append(delta["text"])
        for error_key in ("internalServerException", "validationException", "runtimeClientError"):
            if error_key in event:
                raise RuntimeError(event[error_key])
    analysis = json.loads("".join(text_parts))
    if analysis != SAFE_ANALYSIS:
        raise RuntimeError("AgentCore response did not match the safe output contract.")

    artifact_key = f"output/{job_id}/analysis.json"
    s3.put_object(
        Bucket=BUCKET,
        Key=artifact_key,
        Body=json.dumps(analysis, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )
    return {
        "jobId": job_id,
        "status": "analysis-ready",
        "analysis": analysis,
        "analysisS3Uri": f"s3://{BUCKET}/{artifact_key}",
        "video": {"key": video_key, "sizeBytes": video_metadata["ContentLength"]},
        "note": "Video upload is verified. Frame extraction and rendered overlays remain to be added.",
    }


def _get_json(key: str, default=None):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except Exception:  # missing object -> default (NoSuchKey differs between real and fake clients)
        return default


def _put_json(key: str, doc: dict) -> None:
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(doc, ensure_ascii=False).encode("utf-8"),
                  ContentType="application/json")


def _roster(raw) -> dict:
    """Validate the optional on-court roster: two teams, jersey shade/colour, jersey numbers."""
    teams = raw.get("teams") if isinstance(raw, dict) else None
    if not isinstance(teams, list) or len(teams) != 2:
        raise ValueError("Roster needs exactly two teams.")
    out = []
    for team in teams:
        abbr, jersey = str(team.get("abbr", "")), str(team.get("jersey", ""))
        if not re.fullmatch(r"[A-Z]{2,4}", abbr) or not re.fullmatch(r"light|dark|#[0-9a-fA-F]{6}", jersey):
            raise ValueError("Each team needs abbr (e.g. HOU) and jersey (light, dark or #rrggbb).")
        players = team.get("players", [])
        if not isinstance(players, list) or len(players) > 20:
            raise ValueError("Players must be a list of at most 20.")
        clean = []
        for player in players:
            number = str(player.get("number", ""))
            if not re.fullmatch(r"\d{1,2}", number):
                raise ValueError(f"Invalid jersey number: {number!r}")
            clean.append({"number": number, "name": str(player.get("name") or "")[:60] or None,
                          "player_id": str(player.get("player_id") or "")[:20] or None})
        out.append({"abbr": abbr, "jersey": jersey, "players": clean})
    return {"teams": out}


def _start(job_id: str, start_at: str) -> str:
    request = _get_json(f"runs/{job_id}/request.json")
    if request is None:
        raise ValueError("Unknown job.")
    execution = sfn.start_execution(
        stateMachineArn=STATE_MACHINE_ARN, name=f"{job_id[:8]}-{start_at}-{int(time.time())}",
        input=json.dumps({"run_id": job_id, "video_key": request["videoKey"], "start_at": start_at}))
    status = _get_json(f"runs/{job_id}/status.json", {"history": []})
    status.update(execution_arn=execution["executionArn"], stage=start_at, state="queued", error=None)
    _put_json(f"runs/{job_id}/status.json", status)
    return execution["executionArn"]


def _create_job(payload: dict) -> dict:
    job_id = str(uuid.UUID(payload["jobId"]))
    video_key = payload["videoKey"]
    if not video_key.startswith(f"input/{job_id}/video/"):
        raise ValueError("The video key does not belong to this job.")
    s3.head_object(Bucket=BUCKET, Key=video_key)
    draw_team = payload.get("drawTeam")
    if draw_team is not None and draw_team not in DRAW_TEAMS:
        raise ValueError(f"drawTeam must be one of {', '.join(DRAW_TEAMS)}")
    _put_json(f"runs/{job_id}/request.json", {"videoKey": video_key, "drawTeam": draw_team, "created_at": int(time.time())})
    data_key = payload.get("dataKey")
    if data_key:  # official deep-court data: JSON only for the pipeline adapter (stage 7)
        if not data_key.startswith(f"input/{job_id}/data/") or not data_key.lower().endswith(".json"):
            raise ValueError("The data key must be a JSON upload for this job.")
        if s3.head_object(Bucket=BUCKET, Key=data_key)["ContentLength"] > 5 * 1024 * 1024:
            raise ValueError("Official data must be 5 MB or smaller.")
        json.loads(s3.get_object(Bucket=BUCKET, Key=data_key)["Body"].read())  # reject non-JSON early
        s3.copy_object(Bucket=BUCKET, Key=f"runs/{job_id}/official_data.json",
                       CopySource={"Bucket": BUCKET, "Key": data_key}, ContentType="application/json",
                       MetadataDirective="REPLACE")
    if payload.get("roster"):
        _put_json(f"runs/{job_id}/roster.json", _roster(payload["roster"]))
    return {"jobId": job_id, "status": "queued", "executionArn": _start(job_id, "normalize")}


def _get_job(job_id: str) -> dict:
    prefix = f"runs/{job_id}/"
    status = _get_json(prefix + "status.json")
    if status is None:
        raise ValueError("Unknown job.")
    if status.get("execution_arn") and status.get("state") not in ("completed", "failed"):
        execution = sfn.describe_execution(executionArn=status["execution_arn"])
        if execution["status"] in ("FAILED", "TIMED_OUT", "ABORTED"):
            status.update(state="failed", error=status.get("error") or f"Pipeline {execution['status'].lower()}")
    frames = _get_json(prefix + "frames/index.json", {"frames": []})
    finished = {h.get("stage") for h in status.get("history", []) if h.get("state") in ("done", "completed")}
    completed = status.get("state") == "completed"
    return {
        "jobId": job_id, "stage": status.get("stage"), "state": status.get("state"),
        "message": status.get("message"), "error": status.get("error"), "updatedAt": status.get("updated_at"),
        "keyframes": [{"f": f, "url": f"/{prefix}frames/f{f:04d}.jpg"} for f in frames["frames"]],
        "frameSize": [frames.get("width"), frames.get("height")],
        "reviewVideoUrl": f"/{prefix}debug.mp4" if "review_render" in finished else None,
        "identitiesUrl": f"/{prefix}identities.json", "homographyUrl": f"/{prefix}homography.json",
        "finalVideoUrl": f"/{prefix}final.mp4" if completed else None,
        "captionsUrl": f"/{prefix}captions.vtt" if completed else None,
        "posterUrl": f"/{prefix}poster.jpg" if completed else None,
        "analysisUrl": f"/{prefix}analysis.json" if completed else None,
    }


def _court_points(job_id: str, payload: dict) -> dict:
    anchors = payload.get("anchors")
    if not isinstance(anchors, list) or not 1 <= len(anchors) <= 10:
        raise ValueError("Send 1-10 anchors.")
    clean = []
    for anchor in anchors:
        points = anchor.get("points")
        if not isinstance(points, list) or not 4 <= len(points) <= 20:
            raise ValueError("Each anchor needs 4-20 points.")
        rows = []
        for point in points:
            name, px = str(point.get("name", "")), point.get("px")
            if not re.fullmatch(r"[A-Za-z0-9_]{3,40}", name):
                raise ValueError(f"Invalid landmark name: {name!r}")
            if not (isinstance(px, list) and len(px) == 2 and all(isinstance(v, (int, float)) and 0 <= v <= 8000 for v in px)):
                raise ValueError("px must be [x, y] in frame pixels.")
            rows.append({"name": name, "px": [float(px[0]), float(px[1])]})
        clean.append({"f": int(anchor["f"]), "points": rows})
    prefix = f"runs/{job_id}/"
    if _get_json(prefix + "request.json") is None:
        raise ValueError("Unknown job.")
    _put_json(prefix + "court_points.json", {"anchors": clean})
    token = _get_json(prefix + "task_token.json")
    if token:
        s3.delete_object(Bucket=BUCKET, Key=prefix + "task_token.json")
        try:
            sfn.send_task_success(taskToken=token["token"], output="{}")
            return {"jobId": job_id, "resumed": True}
        except Exception as error:  # expired/used token: start a fresh run from the court stage
            print(json.dumps({"warning": "task token rejected", "error": str(error)}))
    return {"jobId": job_id, "resumed": False, "executionArn": _start(job_id, "court")}


def _jobs(path: str, method: str, payload: dict) -> dict | None:
    match = JOB_ROUTE.search(path)
    if not match:
        return None
    job_id, action = match.group(1), match.group(2)
    if job_id is None:
        return _create_job(payload) if method == "POST" else None
    job_id = str(uuid.UUID(job_id))
    if action is None and method == "GET":
        return _get_job(job_id)
    if action == "court-points" and method in ("PUT", "POST"):
        return _court_points(job_id, payload)
    if action == "rerun" and method == "POST":
        start_at = payload.get("from", "court")
        if start_at not in RERUN_STAGES:
            raise ValueError(f"from must be one of {', '.join(RERUN_STAGES)}")
        return {"jobId": job_id, "executionArn": _start(job_id, start_at)}
    return None


def main(event: dict, _context: object) -> dict:
    try:
        path = event.get("path", "").rstrip("/")
        payload = _body(event)
        if path.endswith("/health") and event.get("httpMethod") == "GET":
            return _response(200, {"status": "ok", "service": "courtvision-api"})
        if path.endswith("/upload-url"):
            return _response(200, _upload_url(payload))
        if path.endswith("/analyze"):
            return _response(200, _analyze(payload))
        if "/api/jobs" in path:
            result = _jobs(path, event.get("httpMethod", ""), payload)
            if result is not None:
                return _response(200, result)
        return _response(404, {"error": "Route not found."})
    except (KeyError, ValueError, json.JSONDecodeError) as error:
        return _response(400, {"error": str(error)})
    except Exception as error:  # Lambda/API Gateway reports unexpected AWS failures.
        print(json.dumps({"error": str(error), "path": event.get("path", "")}))
        return _response(502, {"error": "Analysis failed. Check the job details and try again."})
