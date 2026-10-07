# CourtVision AI · Team36

NBA × AWS Hackathon starter for turning deep-court data and possession video
into an interactive tactical story.

## Current milestone

- Private S3-hosted static web application
- CloudFront distribution with Origin Access Control
- Infrastructure defined with AWS CDK in TypeScript
- Bedrock Claude smoke-test script using the approved model ID

The upload, AgentCore and video-processing APIs are intentionally not connected
yet. They are the next milestone after the delivery skeleton is verified.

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

## Deploy the web skeleton

Review changes before deploying:

```bash
npm run diff
npm run deploy
```

The deployment prints `CloudFrontUrl`. Do not submit that URL to the participant
portal until the end-to-end Agent workflow has been verified.

## Test the approved Claude model

This makes a real Bedrock request and may incur a small charge:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r agent/requirements.txt
AWS_PROFILE=nba python agent/bedrock_smoke_test.py
```

