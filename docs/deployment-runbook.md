# Deployment / recovery playbook

## 0. Starting point
Existing stack: \`BroadcastCodeStack\`. Repo currently defines two private S3 buckets, CloudFront, API Gateway, Lambda API, AgentCore Harness. The Lambda imports the pre-provisioned \`NBAHackathonWorkloadRole\` rather than creating a new one. Frontend remains in \`frontend/dist\` as static files.

## 1. Build & synth without AWS access
\`\`\`bash
bash scripts/deploy.sh --synth-only
python3 -m unittest discover -s tests -v
\`\`\`
This validates code/synth, **not** live permissions or a working AgentCore.

## 2. Obtain role credentials
Use the **official Team Portal** instructions to refresh the temporary AWS CLI session/profile. Do not paste secrets into Codex, Claude, ChatGPT or GitHub. Verify Region and account through the Portal. Do not use the example account ID from anyone else's screenshot.

\`\`\`bash
export AWS_PROFILE=nba
export AWS_REGION=us-east-1
export EXPECTED_AWS_ACCOUNT_ID=YOUR_ACTUAL_12_DIGIT_TEAM_ACCOUNT
bash scripts/preflight.sh
\`\`\`
The preflight uses only STS to compare account IDs. If credentials are missing, fail safely.

## 3. Deploy / recover idempotently
\`\`\`bash
bash scripts/deploy.sh
\`\`\`
This script: npm ci -> TS check -> STS identity guard -> cdk deploy -> read stack outputs -> sync \`frontend/dist\` to dedicated site S3 bucket -> invalidate CloudFront -> smoke test front page and \`/api/health\`.

CloudFront URL and bucket name may change after organizers reset resources. Never hardcode old URL in frontend/API.
The script calls no \`cdk destroy\`. \`aws s3 sync --delete\` is constrained to the generated **site** bucket, not upload/result storage. AWS user permissions and bootstrap still need organizer approval.

## 4. If verification fails
- **STS / incorrect account:** stop, refresh credentials, check account ID. Never bypass guard.
- **CDK bootstrap or IAM AccessDenied:** copy redacted error, contact the event AWS staff.
- **CloudFront 403:** confirm site bucket contains \`index.html\`, inspect OAC policy, wait for distribution propagation.
- **/api/health fails:** check Lambda/API Gateway deployment and CloudFront \`api/*\` routing.
- **AgentCore invoke fails:** run existing \`agent/invoke_harness.py\` with the *correct* ARN from CDK Output and approved profile; health is not an AgentCore test.

## 5. Event deadline
As per training notes: exam video at 18:00; final private-repo commit and CloudFront URL submission by **20:00 (2026-10-10)**. Submit a known-working URL early and re-submit/update if the organizer interface permits. Do not wait for last-minute deployment.
