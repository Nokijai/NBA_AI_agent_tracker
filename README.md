# CourtVision AI · Team36

Hackathon project: NBA annotated video, tactical reasoning, and interactive CloudFront presentation.

## Implementation status (read before deployment)

- Deployed from merged `main` to the confirmed Team36 account (`342118740427`, `us-east-1`) on 2026-10-10. `BroadcastCodeStack` and the CloudFront distribution report deployed; homepage and `/api/health` smoke checks passed. The public site is https://dp9r75kc4wgdr.cloudfront.net.
- The deployed stack includes private S3 uploads/results, API Gateway + Lambda, a Step Functions video worker, CloudFront, and existing Bedrock AgentCore Harnesses. Worker stages now include detection/tracking, scorebug event extraction, official-data joining, video-derived metrics, storyboard generation, Polly voice, broadcast rendering, and publishing.
- PR #5 added the CloudFront artifact allowlist: review assets plus `final.mp4`, `captions.vtt`, `poster.jpg`, and `analysis.json`; internal job/task-token files do not have a broad public `runs/*` route.
- A Team36 Step Functions execution completed at 16:45 UTC+8 on 2026-10-10 and published `analysis.json`, `final.mp4`, `captions.vtt`, and `poster.jpg`. Public API status, artifact HEAD requests, and advancing browser playback were checked. Tactical accuracy still requires human review. Detection tracks are estimates and are not confirmed player identities. Official advanced metrics and arbitrary-game data ingestion are not established.
- Delivery fixes were deployed from merged PRs #6 and #7. A corrected storyboard-to-publish rerun completed at 17:10 UTC+8 with estimated OCR provenance, WebVTT metadata, and advancing browser playback. See `docs/hackathon-run-log-2026-10-10.md` for the exact checks and remaining evidence limits.
- A second authorized job subsequently completed a full normalize-to-publish regression. The source, normalized, and final files each have an AAC stream; final playback advanced in the browser. Its tactical claims and jersey identities still need human review, and no official advanced metrics were uploaded for that job.
- Local frame extraction and rendering utilities remain useful for offline review. Demo fixtures must remain labeled as demos.

## Local code validation (AWS not needed)

Requirements: Node.js 20+, Python 3.10+.

    bash scripts/deploy.sh --synth-only
    python3 -m unittest discover -s tests -v

Optional offline frame extraction (needs ffmpeg and ffprobe):

    python3 services/video_pipeline/extract_frames.py --input ./authorized-test-video.mp4 --output-dir ./.local/video-test --fps 1

This writes actual frame JPEGs and a timestamp manifest. It is not yet a basketball tracker.

Offline MP4 overlay demo (uses synthetic fixture, requires OpenCV):

    python3 -m pip install opencv-python-headless
    python3 services/video_pipeline/render_video.py --input ./authorized-test-video.mp4 --analysis fixtures/mock-analysis.json --output .local/demo-overlay.mp4

The sample is explicitly watermarked DEMO and is not genuine tactical analysis.

## AWS deployment / disaster recovery

First obtain fresh temporary AWS CLI permissions via the official Team Portal. Confirm your assigned 12-digit AWS Account ID. Do not paste credentials into AI chats or commit them.

    export AWS_PROFILE=nba
    export AWS_REGION=us-east-1
    export EXPECTED_AWS_ACCOUNT_ID=YOUR_ACTUAL_12_DIGIT_TEAM_ACCOUNT
    bash scripts/preflight.sh
    bash scripts/deploy.sh

This performs npm ci -> TS build -> STS account guard -> CDK deploy -> frontend/dist sync (site bucket only) -> CloudFront invalidation -> public website/API smoke test. The new CloudFront URL is printed and CDK outputs are stored under ignored .deploy/outputs.json.

Region us-east-1, the existing NBAHackathonWorkloadRole, and Bedrock AgentCore Harness reflect this repo's configuration; check Portal if the actual event environment differs. Some IAM permissions are restricted. Do not try to bypass them.

For the existing AgentCore invocation, set AGENTCORE_HARNESS_ARN from the fresh AgentHarnessArn CDK output and run agent/invoke_harness.py with the official AWS CLI profile (after installing agent/requirements.txt). This invokes paid AWS services.

## Documentation

- docs/architecture-v2.md — known rules, proposed architecture, current gaps.
- docs/deployment-runbook.md — exact deployment and troubleshooting steps.
- packages/contracts/analysis.schema.json — shared event/overlay/commentary schema.
- AGENTS.md / CLAUDE.md — Codex and Claude Code collaboration rules.

```bash
python agent/invoke_harness.py
```

## Deployment automation (new)

The current AWS account may be reset by organizers; do not rely on a prior
CloudFront URL persisting. See [deploy/recovery guide](docs/deployment-playbook.md).

```bash
# Offline CDK synthesis; no AWS session needed
bash scripts/deploy.sh --dry-run

# With official Team Portal AWS CLI session:
export AWS_PROFILE=nba
export AWS_REGION=us-east-1
export EXPECTED_AWS_ACCOUNT_ID=<official-12-digit-account>
bash scripts/preflight.sh
bash scripts/deploy.sh
```

The deployment on 2026-10-10 updated CDK, synced the static site, completed a
CloudFront invalidation, and passed homepage plus `/api/health` checks. A later
Team36 run completed all pipeline stages and produced the expected final files.
`scripts/deploy.sh` now uses Bash 3.2-compatible output parsing.

## Offline development and baseline video tracking

```bash
bash scripts/local-dev.sh   # frontend + clearly labeled mock backend; no AWS required
```

For actual local computer-vision frame tracking and annotated MP4 export,
see [vision pipeline](docs/vision-pipeline.md). Requires local YOLO COCO
weights, ffmpeg, and Python dependencies; it does not yet invoke AWS AgentCore.

## System design and competition-day contracts

- [Current vs target AWS architecture](docs/system-architecture.md)
- [Proposed versioned analysis contract](packages/contracts/analysis.schema.json)
- [Clearly labeled UI mock result](fixtures/mock-analysis.json)
- [Competition-day checklist](docs/competition-day.md)

## Public live smoke tests (after CloudFront deployment)

No AWS CLI credentials needed to test public front/API availability:

```bash
python3 tools/live_smoke_test.py --url https://YOUR_DOMAIN.cloudfront.net
```

To intentionally generate and upload one **synthetic** one-second video and one
JSON test file, then invoke the **real** AgentCore Harness exactly once (may
incur AWS charges), add `--invoke-agent`. Requires FFmpeg. This proves S3
upload and data-only AgentCore routing, **not** video frame understanding.
Never put credentials or an official competition clip in the smoke test.

## Team work

Codex: CDK, deployment, vision, video renderer.
Claude Code: frontend, backend.
Coordinate shared API schemas in PRs and always identify demo data as demos.

## Deadline

Provided training notes specify exam video at 18:00 and last GitHub commit + CloudFront URL submission by 20:00, October 10, 2026. Aim to verify and submit early.
