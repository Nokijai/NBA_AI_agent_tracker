# CourtVision AI — current implementation and target architecture

> Historical architecture proposal. The worker, Step Functions and job API
> described below as future work have since been deployed. See `README.md`
> and `docs/hackathon-run-log-2026-10-10.md` for observed status.

## Competition constraints

- GitHub repository must remain **private** and connected in Team Portal.
- Deployed website must use a **CloudFront URL**.
- Infrastructure must be deployed with **AWS CDK**.
- AI agent capability must use the organizer-approved **AWS Agent service**.
- Use the assigned team account and designated region; verify at the live portal.
- Keep source videos licensed and secret keys out of GitHub.

The team repository currently uses AgentCore Harness, us-east-1 and the existing
NBAHackathonWorkloadRole. These are *team implementation details*, not an
official promise that resources/IAM permissions survive an environment reset.

## Current baseline (exists in repository)

```text
Browser -- CloudFront -- private S3 static origin
      \-- /api/* -- API Gateway -- Lambda
                              |-- pre-signed S3 video/data upload
                              |-- structured data -> AgentCore Harness
                              \-- safe result JSON in private S3
```

The AgentCore prompt currently returns a strict data acknowledgement only.
It does not interpret actual NBA footage or produce video overlays.
A separate offline command-line baseline can track YOLO person/ball candidates,
create a frame-level JSON timeline, and export annotated H.264 MP4.

## Target architecture (not yet deployed)

```text
CloudFront + private S3 web ---- React video player / charts / export
                |
           /api/* routing
                |
      API Gateway -> Lambda create/read job
                |
       Presigned S3 input + DynamoDB job status
                |
       Step Functions orchestration
           |              |
     Vision worker      AgentCore agent
     CPU container      supported Bedrock model
     (optional GPU        + validated official metrics
      if approved)        + evidence-based commentary
           |              |
           +--- aligned event and overlay JSON
                        |
               FFmpeg H.264 renderer
                        |
           private S3 output + signed playback URL
```

### Concrete service choices and fallback

| Layer | First deployable route | Conditional upgrade |
| --- | --- | --- |
| Frontend | Existing S3/CloudFront static site | React + Vite build from teammate |
| API | Existing API Gateway + Lambda | Versioned async Jobs API |
| AI Agent | Existing AgentCore Harness | Add validated tactical tools/prompts |
| Vision | Local YOLO proof-of-pipeline | AWS worker after permissions/container support verified |
| Job state | Result JSON in S3 | DynamoDB + Step Functions |
| Video output | Local FFmpeg H.264 MP4 | Containerized renderer after IAM/ECR/CDK validation |
| Logs | Lambda logs when permitted | CloudWatch structured per-job tracing |

Deploying more managed services merely to increase count is not an acceptable
substitute for a reliable and accurate demo. Never claim an optional layer is
deployed when it remains local.

## Processing contract and evidence

1. Store **actual selected video and official data** only after user upload.
2. Extract/track player/ball candidates. Track ID is not player identity.
3. Align official metrics to the correct possession/time/player, with the
   source's actual units and definitions; leave unknowns null.
4. Agent may explain events supported by aligned evidence, with uncertainty.
5. Generate time-coded overlays; avoid covering the live court action.
6. Render H.264 MP4 with audio retained where available.
7. Return a result JSON with provenance for each label and metric.

**Critical:** NBA expected FG%, gravity and win impact must not be fabricated
from raw video. Official values and estimates should have visibly different
source labels, and unsupported model claims should be omitted.

## Proposed API v1 (future endpoints; NOT implemented yet)

- `POST /api/jobs` -> id, status, input file upload intents
- `GET /api/jobs/{id}` -> queued/running/completed/failed + progress
- `GET /api/jobs/{id}/result` -> versioned analysis contract
- `GET /api/jobs/{id}/video` -> time-limited signed H.264 URL
- `GET /api/health` -> implemented in current deployment

The current existing endpoints are `POST /api/upload-url` and
`POST /api/analyze`, whose result is **not** the versioned job contract.
Coordinate with frontend/backend teammate before switching endpoint versions.

## Recovery and deployment

The official notes do not guarantee persistence of practice resources.
Deployment is an **idempotent CDK create/update** followed by website S3 sync
and CloudFront invalidation. It does not destroy stacks or bypass IAM.
Require STS account matching before any AWS mutation.

See `docs/deployment-playbook.md` and `docs/vision-pipeline.md`.
