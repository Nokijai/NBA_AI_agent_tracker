#!/usr/bin/env bash
# Offline regression: never contact an AWS account.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/aws" <<'AWS_MOCK'
#!/usr/bin/env bash
if [ "$1" = "sts" ]; then
  echo '{"Account":"123456789012","Arn":"arn:aws:sts::123456789012:assumed-role/Test/Session"}'
  exit 0
fi
if [ "$1" = "cloudformation" ]; then
  echo "AccessDenied: simulated by test" >&2
  exit 255
fi
echo "Unexpected AWS operation attempted" >&2
exit 99
AWS_MOCK
chmod +x "$tmp/aws"
export PATH="$tmp:$PATH" AWS_PROFILE=nba AWS_REGION=us-east-1
export EXPECTED_AWS_ACCOUNT_ID=123456789012
bash scripts/preflight.sh | grep -q "Preflight finished"
export EXPECTED_AWS_ACCOUNT_ID=999999999999
if bash scripts/preflight.sh >/dev/null 2>&1; then
  echo "Wrong-account protection failed" >&2
  exit 1
fi
export EXPECTED_AWS_ACCOUNT_ID=123456789012 AWS_REGION=eu-west-1
if bash scripts/preflight.sh >/dev/null 2>&1; then
  echo "Region restriction failed" >&2
  exit 1
fi
echo "OK: preflight accepts the expected account and rejects wrong account/region."
