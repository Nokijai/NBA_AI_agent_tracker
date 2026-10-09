#!/usr/bin/env bash
# Public smoke test: a successful web page AND JSON backend health are required.
set -euo pipefail
if [ "$#" -ne 1 ]; then
  echo "Usage: bash scripts/verify.sh https://YOUR_ID.cloudfront.net" >&2
  exit 2
fi
URL="$1"
URL="$(printf '%s' "$URL" | sed 's:/*$::')"
case "$URL" in
  https://*.cloudfront.net) ;;
  *) echo "ERROR: only a CloudFront HTTPS URL is accepted." >&2; exit 2 ;;
esac
for cmd in curl python3; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "Missing: $cmd" >&2; exit 2; }
done

ATTEMPTS="$(printenv VERIFY_ATTEMPTS || true)"
[ -n "$ATTEMPTS" ] || ATTEMPTS=8
case "$ATTEMPTS" in *[!0-9]*|"") echo "Invalid VERIFY_ATTEMPTS" >&2; exit 2;; esac
[ "$ATTEMPTS" -ge 1 ] && [ "$ATTEMPTS" -le 30 ] || exit 2

i=1
while [ "$i" -le "$ATTEMPTS" ]; do
  echo "Smoke check $i/$ATTEMPTS: $URL"
  if curl --fail --silent --show-error --max-time 15 "$URL/" \
       | grep -qi '<html' ; then
    BODY="$(curl --fail --silent --show-error --max-time 15 "$URL/api/health" || true)"
    if printf '%s' "$BODY" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("status")=="ok" and d.get("service")=="courtvision-api"' 2>/dev/null; then
      echo "PASS: frontend HTML and backend JSON health"
      exit 0
    fi
  fi
  i=$((i + 1))
  [ "$i" -le "$ATTEMPTS" ] && sleep 5
done
echo "FAIL: website or API health is unavailable." >&2
exit 1
