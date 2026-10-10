"""Small API Gateway handler for private uploads and AgentCore analysis."""

import csv
import io
import json
import os
import uuid

import boto3


REGION = "us-east-1"
BUCKET = os.environ["UPLOAD_BUCKET"]
HARNESS_ARN = os.environ["HARNESS_ARN"]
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
        return _response(404, {"error": "Route not found."})
    except (KeyError, ValueError, json.JSONDecodeError) as error:
        return _response(400, {"error": str(error)})
    except Exception as error:  # Lambda/API Gateway reports unexpected AWS failures.
        print(json.dumps({"error": str(error), "path": event.get("path", "")}))
        return _response(502, {"error": "Analysis failed. Check the job details and try again."})
