#!/usr/bin/env bash
# Read-only AWS identity/region guard. Never prints secrets.
set -euo pipefail

AWS_PROFILE="$(printenv AWS_PROFILE || true)"
REGION="$(printenv AWS_REGION || true)"
EXPECTED="$(printenv EXPECTED_AWS_ACCOUNT_ID || true)"
[ -n "$AWS_PROFILE" ] || AWS_PROFILE="nba"
[ -n "$REGION" ] || REGION="us-east-1"

if [ "$REGION" != "us-east-1" ]; then
  echo "ERROR: expected Region us-east-1, got $REGION" >&2
  exit 2
fi
if ! [[ "$EXPECTED" =~ ^[0-9]{12}$ ]]; then
  echo "ERROR: set EXPECTED_AWS_ACCOUNT_ID to the 12-digit account shown in your team portal." >&2
  exit 2
fi
if ! command -v aws >/dev/null 2>&1; then
  echo "ERROR: AWS CLI is missing. Follow the team portal's AWS CLI instructions." >&2
  exit 2
fi

echo "Checking AWS identity using profile '$AWS_PROFILE' in $REGION..."
if ! ACTUAL="$(aws sts get-caller-identity --profile "$AWS_PROFILE" --region "$REGION" --query Account --output text)"; then
  echo "ERROR: cannot obtain AWS identity. Refresh portal switch-role credentials; do not reuse expired keys." >&2
  exit 3
fi
if [ "$ACTUAL" != "$EXPECTED" ]; then
  echo "ERROR: account mismatch: expected $EXPECTED, received $ACTUAL. Deployment aborted." >&2
  exit 4
fi
echo "OK: AWS account $ACTUAL, region $REGION"
echo "NOTE: STS identity success does not prove CDK, CloudFormation, S3, CloudFront or AgentCore permissions."
