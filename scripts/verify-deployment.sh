#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
test -f .deploy/outputs.json || { echo "Missing .deploy/outputs.json" >&2; exit 1; }
url="$(python3 - <<'PY'
import json
print(json.load(open('.deploy/outputs.json',encoding='utf-8'))['BroadcastCodeStack']['CloudFrontUrl'].rstrip('/'))
PY
)"
echo "Checking $url"
ok=false
for attempt in 1 2 3 4 5 6 7 8; do
  if curl -fsSL --max-time 20 "$url/" -o /dev/null; then ok=true; break; fi
  sleep 8
done
[ "$ok" = true ] || { echo "CloudFront homepage unavailable" >&2; exit 1; }
payload="$(curl -fsSL --max-time 20 "$url/api/health")" || {
  echo "API health unavailable; homepage alone is insufficient" >&2; exit 1;
}
printf '%s' "$payload" | python3 -c 'import json,sys; assert json.load(sys.stdin).get("status") == "ok"'
echo "OK: frontend and backend health reachable. AgentCore and video rendering require separate E2E tests."
