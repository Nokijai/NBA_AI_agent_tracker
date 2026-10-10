# CourtVision architecture — competition implementation plan (2026-10-10)

> Historical planning snapshot. The current deployment includes Step Functions,
> a video worker, AgentCore storyboard Harness, and final MP4 publication.
> See `README.md` and `docs/hackathon-run-log-2026-10-10.md` for observed status.

## What is known vs unknown

**From the provided 2026-09-28 training notes:** private connected GitHub repository, CloudFront URL, deployment via AWS CDK, Agent deployed into the competition-designated AWS agent service, assigned team AWS account, fixed region, and a hard 20:00 code/URL deadline. A preliminary copy of those notes identified the region and agent service imprecisely.

**From this repository's own code/docs (not independently confirmed competition rules):** us-east-1, Amazon Bedrock AgentCore Harness, and an existing \`NBAHackathonWorkloadRole\`. The starter was reportedly deployed previously. This does not prove that AWS permissions/resources remain active.

**Unknown:** current AWS permissions, whether contest resources are reset, model quota, CloudFormation bootstrap status, video format/metadata, available frame processing compute. Verify using permitted Portal/CLI instructions; never infer permissions from a working CloudFront page alone.

## Target architecture

\`\`\`text
Browser -> CloudFront -> private S3 (web)
                  +--> /api/* -> API Gateway -> Lambda API
                                     |               |
                                     |          S3 uploads/results
                                     +--> AgentCore Harness -> Bedrock
                                     |
                  future async job orchestrator (Step Functions or approved equivalent)
                                     |
                              frame extraction / vision
                                     |
                           evidence + official data join
                                     |
                           AI tactics / JSON timeline
                                     |
                           FFmpeg annotated MP4 -> S3
\`\`\`

The current code handles S3 uploads, data acknowledgement, and AgentCore invocation; it does **not** yet interpret game footage or render annotated videos. Preserve truthful "not analyzed" states.

## Data contract

Shared output schema: \`packages/contracts/analysis.schema.json\`. Events must indicate \`official\`, \`estimated\`, \`inferred\`, or \`manual\` source. Confidence values may be null. \`fixtures/mock-analysis.json\` is unmistakably marked \`is_demo: true\`. Align UI and backend against this contract before implementing new APIs.

## Worker strategy

1. **Implemented foundation:** local \`services/video_pipeline/extract_frames.py\` extracts timestamped frames with FFmpeg and manifest; this is not detection.
2. **Next:** light player/ball detection and tracking module; validate each output with video frames. Avoid treating camera motion/occlusion as player motion.
3. **Next:** align provided official team metrics to timestamps, respecting their provenance and definitions.
4. **Next:** invoke approved AgentCore agent with structured observations, request conservative tactical explanation.
5. **Implemented offline building block:** render a supplied event/overlay/commentary timeline into an annotated MP4 using OpenCV (and FFmpeg for optional audio). The demo fixture is watermarked. Still **next:** generate this timeline automatically from real video evidence and official metrics.
6. **Next:** async job status, retry/error handling, presigned result playback.

Do not make AgentCore itself execute GPU-intensive vision; keep it as reasoning/tool orchestration and use a separately permission-checked worker service.

## Operational priority

P0: preserve working CDK/CloudFront/AgentCore, add repeatable deploy and health checks.
P1: actual end-to-end video processing + a truthful result.
P2: tracking, overlay graphics, tactical interpretation, rich dashboard.
P3: optional speech, advanced 3D annotations, extra services.

## Team boundaries

Codex: CDK, deploy/recovery, vision, FFmpeg renderer.
Claude Code: frontend experience, API route contracts, upload/progress UX.
Shared: \`packages/contracts/\`, tests, integration docs.

## Risk register

- **STS credentials expired:** refresh via Portal; never store tokens in Git.
- **Stack is gone:** deploy CDK into verified team account; outputs may change. Update Portal URL.
- **PermissionDenied / missing CDK bootstrap:** stop and ask organizer. Do not try prohibited privilege escalation.
- **GPU inaccessible:** run sparse frame extraction and conservative annotations; quality may suffer.
- **AgentCore unavailable:** local/mock keeps development moving, but is not a compliant competition submission.
- **CloudFront works but API fails:** /api/health independent test; test real AgentCore separately.
- **18:00 test video arrives:** run existing pipeline and verify rendered result; finalize significantly before 20:00.

## Explicitly excluded

No live streaming requirement, no unsupported claim of real-time tracking, no unlicensed NBA footage, and no invented official advanced analytics.
