#!/usr/bin/env bash
# Repeatable team-account deployment: CDK -> static assets -> CloudFront -> verification.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export AWS_PROFILE="$(printenv AWS_PROFILE || true)"
export AWS_REGION="$(printenv AWS_REGION || true)"
[ -n "$AWS_PROFILE" ] || export AWS_PROFILE="nba"
[ -n "$AWS_REGION" ] || export AWS_REGION="us-east-1"
export AWS_DEFAULT_REGION="$AWS_REGION"

MODE="deploy"
if [ "$#" -gt 1 ]; then
  echo "Usage: bash scripts/deploy.sh [--synth-only]" >&2
  exit 2
fi
if [ "$#" -eq 1 ]; then
  if [ "$1" != "--synth-only" ]; then
    echo "Unknown option: $1" >&2; exit 2
  fi
  MODE="synth"
fi

for binary in node npm npx python3; do
  if ! command -v "$binary" >/dev/null 2>&1; then
    echo "ERROR: missing dependency: $binary" >&2; exit 2
  fi
done

echo "[1/6] Installing locked dependencies and checking TypeScript"
npm ci
npm run build

if [ "$MODE" = "synth" ]; then
  # Enables local CloudFormation synthesis without touching the contest AWS account.
  export CDK_DEFAULT_ACCOUNT="$(printenv EXPECTED_AWS_ACCOUNT_ID || true)"
  [ -n "$CDK_DEFAULT_ACCOUNT" ] || export CDK_DEFAULT_ACCOUNT="111111111111"
  export CDK_DEFAULT_REGION="us-east-1"
  echo "[2/6] Synthesizing CDK only (no AWS calls intended)"
  npx cdk synth BroadcastCodeStack
  echo "SUCCESS: CDK synthesized. No AWS resources were deployed."
  exit 0
fi

echo "[2/6] Checking team-account identity"
bash scripts/preflight.sh
echo "[3/6] Deploying CDK stack"
mkdir -p .deploy
OUTPUT_JSON=".deploy/cdk-outputs.json"
npx cdk deploy BroadcastCodeStack --profile "$AWS_PROFILE" \
  --require-approval never --outputs-file "$OUTPUT_JSON"

read_output() {
  python3 - "$OUTPUT_JSON" "$1" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    outputs = json.load(f)
value = outputs.get("BroadcastCodeStack", {}).get(sys.argv[2])
if not value or not isinstance(value, str):
    raise SystemExit("Missing CDK output: " + sys.argv[2])
print(value)
PY
}
SITE_BUCKET="$(read_output SiteBucketName)"
CF_ID="$(read_output CloudFrontDistributionId)"
SITE_URL="$(read_output CloudFrontUrl)"
if ! [[ "$SITE_BUCKET" =~ ^[a-z0-9][a-z0-9.-]{2,62}$ && "$CF_ID" =~ ^[A-Z0-9]+$ && "$SITE_URL" == https://*.cloudfront.net ]]; then
  echo "ERROR: CDK outputs look invalid; refusing to upload or invalidate." >&2
  exit 5
fi

echo "[4/6] Syncing static website assets to dedicated site bucket"
test -f frontend/dist/index.html || { echo "ERROR: missing frontend/dist/index.html" >&2; exit 5; }
aws s3 sync frontend/dist "s3://$SITE_BUCKET" --delete \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"

echo "[5/6] Invalidating CloudFront"
aws cloudfront create-invalidation --distribution-id "$CF_ID" \
  --paths "/*" --profile "$AWS_PROFILE" --region "$AWS_REGION" \
  --query "Invalidation.Id" --output text

echo "CloudFront URL: $SITE_URL"
echo "[6/6] Verifying public site and backend health"
if bash scripts/verify.sh "$SITE_URL"; then
  echo "SUCCESS: app deployed and smoke-tested at $SITE_URL"
else
  echo "WARNING: AWS deployment ran, but public verification is not yet passing." >&2
  echo "Check CloudFront propagation, /api/health and CloudWatch before submitting." >&2
  exit 6
fi
