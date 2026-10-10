# Oct 10 hackathon execution checklist (local time)

Based on the September 28 training transcript: the draw is at 08:00, official
exam video is released at 18:00, and private GitHub commit plus CloudFront URL
must be submitted before the **20:00** hard cutoff. The transcript does not
guarantee the AWS rehearsal resources persist.

## Morning: establish a valid scoring baseline

- Confirm private GitHub repository is linked correctly in Team Portal.
- Confirm official team/account/region; renew AWS CLI profile using Portal.
- Run read-only `bash scripts/preflight.sh`.
- Deploy via `bash scripts/deploy.sh`, capture URL and submit once working.
- Test CloudFront site, backend API and **real AgentCore**, not mock.
- Verify model access and record agent errors with no sensitive tokens.
- Run one lawful training sample through actual vision + rendering.
- Keep committing and pushing after each working feature.

## Afternoon: build quality

- Agree on API contract and mock fixture with teammate.
- Complete video loading, tracking, annotated video playback/export.
- Cross-check official NBA metrics and time alignment.
- Show provenance and uncertainty on tactical claims.
- Rehearse end-to-end offline and on approved AWS services.
- Ensure backup fallback demo and video artifacts are still available.

## 18:00 exam video

- Use only the video assigned to the team by morning draw and mark it.
- Preserve original clip. Save output with distinct, versioned filename.
- Analyze and validate real frames; don't fabricate metrics.
- Export H.264, check video duration and playback.
- Update dashboard and final URL while retaining the last working version.

## Internal safety deadline: 19:45

- Push private GitHub branch/merged work as required by submission binding.
- Double-check final CloudFront URL in official Team Portal.
- Verify site and APIs in incognito without AWS console login.
- Check event artifacts and annotation accuracy manually.
- Do not trigger destructive CDK changes, expensive unbounded model calls,
  or large architecture migrations near the hard cutoff.
