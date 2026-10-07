# CourtVision AI · Team36

NBA × AWS Hackathon starter for turning deep-court data and possession video
into an interactive tactical story.

## Current milestone

- Private S3-hosted static web application
- CloudFront distribution with Origin Access Control
- Infrastructure defined with AWS CDK in TypeScript
- Bedrock AgentCore Harness using the pre-provisioned workload role
- Bedrock Claude smoke-test script using the approved model ID

The upload and video-processing APIs are intentionally not connected yet. They
are the next milestone after the delivery and AgentCore skeletons are verified.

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

The deployment prints `SiteBucketName` and `CloudFrontUrl`. Upload the static
files using the generated bucket name, then invalidate CloudFront:

```bash
aws s3 sync frontend/dist s3://YOUR_SITE_BUCKET --delete \
  --profile nba --region us-east-1
aws cloudfront create-invalidation --distribution-id YOUR_DISTRIBUTION_ID \
  --paths "/*" --profile nba --region us-east-1
```

Content upload is separate from infrastructure because the event account does
not allow CloudFormation to create the IAM roles required by CDK's
`BucketDeployment` custom resource. Do not submit the URL to the participant
portal until the end-to-end Agent workflow has been verified.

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
