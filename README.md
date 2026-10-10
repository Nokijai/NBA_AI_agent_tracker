# CourtVision AI · Team36

NBA × AWS Hackathon starter for turning deep-court data and possession video
into an interactive tactical story.

## Current milestone

- Private S3-hosted static web application behind CloudFront Origin Access Control
- CloudFront `/api/*` behavior to API Gateway and a Lambda handler
- Private encrypted S3 upload bucket with short-lived presigned upload forms
- Bedrock AgentCore Harness using the pre-provisioned workload role
- AWS infrastructure defined with CDK in TypeScript; regional resources use `us-east-1`

The web app can upload a selected MP4 and JSON/CSV file to the private Team36
bucket, pass the data file to AgentCore for a constrained JSON acknowledgement,
and save the result artifact in S3. Tactical interpretation is deliberately
disabled until the official metric definitions are available. This milestone
does **not** extract video
frames, analyze video pixels, draw tactical overlays, or render a final video.
Do not upload official training materials until the team is ready to process
them.

## Prerequisites

- Node.js 20+
- AWS CLI v2
- AWS profiles `nba-sso` and `nba`
- All regional resources in `us-east-1`

## Verify locally

```bash
npm install
npm run build
npm run synth
```

## Deploy the application

Review changes before deploying:

```bash
npm run diff
npm run deploy
```

The deployment prints `SiteBucketName`, `CloudFrontUrl`, and `UploadBucketName`.
Upload the static files using the generated site bucket name, then invalidate
CloudFront:

```bash
aws s3 sync frontend/dist s3://YOUR_SITE_BUCKET --delete \
  --profile nba --region us-east-1
aws cloudfront create-invalidation --distribution-id YOUR_DISTRIBUTION_ID \
  --paths "/*" --profile nba --region us-east-1
```

Static-site upload is separate from infrastructure because the event account
does not allow CloudFormation to create the IAM roles required by CDK's
`BucketDeployment` custom resource. The application uses the existing
`NBAHackathonWorkloadRole`; it does not create an API Gateway CloudWatch role.
Do not submit the URL to the participant portal until the end-to-end Agent
workflow and video-processing requirements have been verified.

## Current request flow

1. Browser requests short-lived upload forms through CloudFront `/api/upload-url`.
2. Browser uploads only the files the user selected directly to private S3.
3. Browser calls `/api/analyze`; Lambda reads a small JSON/CSV data file and
   invokes the AgentCore Harness.
4. Lambda stores the constrained JSON result under `output/<job-id>/`.

The first implementation accepts MP4 up to 500 MiB and JSON/CSV up to 2 MiB.
It does not download files from the event bucket automatically.

## Test the approved Claude model

This makes a real Bedrock request and may incur a small charge:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r agent/requirements.txt
AWS_PROFILE=nba python agent/bedrock_smoke_test.py
```

Once the AgentCore Harness is deployed, invoke it with:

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

The script deploys CDK, syncs the static site to S3, invalidates CloudFront,
and smoke-tests homepage plus `/api/health`. It does **not** yet implement
real video frame analysis, annotations or rendered MP4 export.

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
