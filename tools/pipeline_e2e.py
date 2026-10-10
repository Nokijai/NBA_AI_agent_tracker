"""Cloud end-to-end check of the vision pipeline through the public CloudFront URL.

python tools/pipeline_e2e.py https://dxxxx.cloudfront.net clip.mp4 --roster roster.json --court-points court_points.json
Uploads the clip, starts a job, submits court points when the pipeline waits, and prints the result.
This invokes paid AWS services (Lambda, Step Functions, Rekognition, Bedrock).
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.request
import uuid


def call(base: str, path: str, body: dict | None = None, method: str = "GET") -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base_url")
    p.add_argument("video")
    p.add_argument("--roster")
    p.add_argument("--court-points", required=True, help="court_points.json to submit when the pipeline waits")
    p.add_argument("--data", help="official deep-court JSON to attach")
    p.add_argument("--draw-team", choices=["Rockets", "Mavericks"])
    p.add_argument("--timeout", type=int, default=2400)
    a = p.parse_args()
    base = a.base_url.rstrip("/")
    job_id = str(uuid.uuid4())
    up = call(base, "/api/upload-url", {"jobId": job_id, "kind": "video", "filename": "clip.mp4"}, "POST")
    form = [arg for k, v in up["fields"].items() for arg in ("-F", f"{k}={v}")]
    subprocess.run(["curl", "-fsS", *form, "-F", f"file=@{a.video}", up["url"]], check=True)
    roster = json.load(open(a.roster)) if a.roster else None
    data_key = None
    if a.data:
        up_data = call(base, "/api/upload-url", {"jobId": job_id, "kind": "data", "filename": "official.json"}, "POST")
        form = [arg for k, v in up_data["fields"].items() for arg in ("-F", f"{k}={v}")]
        subprocess.run(["curl", "-fsS", *form, "-F", f"file=@{a.data}", up_data["url"]], check=True)
        data_key = up_data["key"]
    call(base, "/api/jobs", {"jobId": job_id, "videoKey": up["key"], "roster": roster, "dataKey": data_key,
                             "drawTeam": a.draw_team}, "POST")
    print(f"job {job_id} started; {base}/#job={job_id}", flush=True)
    began, submitted, last = time.time(), False, None
    while time.time() - began < a.timeout:
        job = call(base, f"/api/jobs/{job_id}")
        now = (job["stage"], job["state"])
        if now != last:
            print(f"{time.time() - began:6.0f}s  {job['stage']}: {job['state']}", flush=True)
            last = now
        if job["state"] == "failed":
            print("FAILED:", job.get("error"))
            return 1
        if job["state"] == "waiting" and not submitted:
            anchors = json.load(open(a.court_points))
            print("court points ->", call(base, f"/api/jobs/{job_id}/court-points", anchors, "PUT"), flush=True)
            submitted = True
        if job["state"] == "completed":
            ident = call(base, job["identitiesUrl"])
            hom = call(base, job["homographyUrl"])
            players = [t for t in ident["tracks"].values() if t["role"] == "player"]
            numbered = sorted({(t["team"], t["number"]) for t in players if t["number"]})
            analysis = call(base, job["analysisUrl"])
            print(json.dumps({"final_video": base + job["finalVideoUrl"], "review_video": base + job["reviewVideoUrl"],
                              "title": analysis.get("title"), "engine": analysis.get("storyboard_engine"),
                              "beats": [(b["start"], b["end"], b.get("headline")) for b in analysis["beats"]],
                              "anchors": hom["anchors"], "drift": hom["validation"], "players_numbered": numbered}, indent=1))
            return 0
        time.sleep(5)
    print("timed out")
    return 1


if __name__ == "__main__":
    sys.exit(main())
