#!/usr/bin/env bash
# Read-only checks. Never creates, changes or deletes AWS resources.
set -Eeuo pipefail
AWS_PROFILE="${AWS_PROFILE:-nba}"
AWS_REGION="${AWS_REGION:-us-east-1}"
EXPECTED_AWS_ACCOUNT_ID="${EXPECTED_AWS_ACCOUNT_ID:-}"
export AWS_PAGER=""
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
for c in aws node npm python3 curl; do
  command -v "$c" >/dev/null 2>&1 || fail "Missing command: $c"
done
[ "$AWS_REGION" = "us-east-1" ] || fail "Expected region us-east-1; verify the live Team Portal if this has changed."
[[ "$EXPECTED_AWS_ACCOUNT_ID" =~ ^[0-9]{12}$ ]] || fail "Set EXPECTED_AWS_ACCOUNT_ID to the official 12-digit team AWS account."
identity="$(aws sts get-caller-identity --profile "$AWS_PROFILE" --region "$AWS_REGION" --output json 2>&1)" || fail "AWS session unavailable: $identity. Renew the session using Team Portal instructions."
actual="$(printf '%s' "$identity" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Account"])')"
arn="$(printf '%s' "$identity" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Arn"])')"
[ "$actual" = "$EXPECTED_AWS_ACCOUNT_ID" ] || fail "Wrong account: expected $EXPECTED_AWS_ACCOUNT_ID, received $actual ($arn)."
printf 'OK: account %s, role %s, region %s\n' "$actual" "$arn" "$AWS_REGION"
if status="$(aws cloudformation describe-stacks --stack-name CDKToolkit --profile "$AWS_PROFILE" --region "$AWS_REGION" --query 'Stacks[0].StackStatus' --output text 2>&1)"; then
  echo "CDK bootstrap stack: $status"
else
  warn "Cannot inspect CDKToolkit (missing or permission denied); ask organizers if deployment requires bootstrapping."
fi
if status="$(aws cloudformation describe-stacks --stack-name BroadcastCodeStack --profile "$AWS_PROFILE" --region "$AWS_REGION" --query 'Stacks[0].StackStatus' --output text 2>&1)"; then
  echo "Application stack: $status"
else
  warn "Application stack missing or inaccessible; CDK will attempt create/update."
fi
echo "Preflight finished. No AWS resources modified."
