#!/usr/bin/env bash
# Run from any directory: source checkout -> CDK -> static S3 -> CloudFront.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
AWS_PROFILE="${AWS_PROFILE:-nba}"
AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_PROFILE AWS_REGION AWS_DEFAULT_REGION="$AWS_REGION" AWS_PAGER=""
MODE=deploy; SKIP_VERIFY=false
for arg in "$@"; do
  case "$arg" in
    --dry-run|--synth-only) MODE=dry-run ;;
    --skip-verify) SKIP_VERIFY=true ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done
npm ci
npm run build
python3 -m py_compile agent/api/handler.py

if [ "$MODE" = dry-run ]; then
  echo "OFFLINE SYNTH ONLY: No AWS resources deployed or verified."
  CDK_DEFAULT_ACCOUNT="${EXPECTED_AWS_ACCOUNT_ID:-111111111111}" \
  CDK_DEFAULT_REGION=us-east-1 npx cdk synth BroadcastCodeStack --no-lookups
  exit 0
fi

bash scripts/preflight.sh
mkdir -p .deploy
npx cdk deploy BroadcastCodeStack --profile "$AWS_PROFILE" \
  --require-approval never --outputs-file .deploy/outputs.json
python3 - <<'PY' > .deploy/outputs.txt
import json
s=json.load(open('.deploy/outputs.json',encoding='utf-8'))['BroadcastCodeStack']
for key in ('SiteBucketName','CloudFrontDistributionId','CloudFrontUrl'):
    if not s.get(key): raise SystemExit('CDK output missing: '+key)
    print(s[key])
PY
mapfile -t out < .deploy/outputs.txt
test -f frontend/dist/index.html || { echo "Missing frontend/dist/index.html" >&2; exit 1; }
aws s3 sync frontend/dist "s3://${out[0]}/" --delete --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws cloudfront create-invalidation --distribution-id "${out[1]}" --paths '/*' \
  --profile "$AWS_PROFILE" --region "$AWS_REGION" >/dev/null
echo "CloudFront URL: ${out[2]}"
if [ "$SKIP_VERIFY" = false ]; then
  bash scripts/verify-deployment.sh
else
  echo "WARN: user skipped deployment verification."
fi
echo "Submit this CloudFront URL in Team Portal; separately verify AgentCore and annotated MP4."
