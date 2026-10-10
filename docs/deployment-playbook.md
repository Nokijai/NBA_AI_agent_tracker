# NBA Hackathon: one-command deploy and recovery

## Source of truth

Training minutes require a private GitHub repository, AWS CDK, a CloudFront URL,
an approved AWS agent service, assigned AWS account and designated region.
Current repository additionally identifies AgentCore Harness, role
`NBAHackathonWorkloadRole` and `us-east-1`; validate these with live Team Portal.
Training does **not** promise resources or permissions from the rehearsal remain.

## Offline (when AWS credentials are unavailable)

```bash
npm ci
npm run build
bash scripts/deploy.sh --dry-run
```

Dry-run runs CDK synthesis without AWS API calls. This does not establish that
IAM permissions, region/model access or an existing stack are healthy.

## When the assigned AWS session is available

1. Obtain current CLI instructions from Team Portal. Never copy access keys to Git.
2. Set `AWS_PROFILE=nba`, `AWS_REGION=us-east-1` and
   `EXPECTED_AWS_ACCOUNT_ID=<verified twelve-digit account>` in your shell.
3. Run `bash scripts/preflight.sh` (read-only account and stack checks).
4. Run `bash scripts/deploy.sh`. It builds, creates/updates CDK resources,
   uploads `frontend/dist` to private S3, invalidates CloudFront, and checks
   frontend and `/api/health` responses.
5. Separately verify the *live* AgentCore response, then the actual video
   analysis and resulting MP4. The mock/data-only implementation is **not**
   full video analysis.
6. Push commits to the linked **private** GitHub repo and save the final
   CloudFront URL to Team Portal before the 20:00 hard deadline.

## Failures and safety

- STS expired: renew through Portal; do not store static AWS keys in scripts.
- Unexpected account: STOP and re-check Switch Role.
- CDKToolkit bootstrap missing or IAM denied: ask organizer support rather
  than attempting unauthorized IAM changes.
- Rollback: inspect CloudFormation events, fix root problem, redeploy.
- Site works but API fails: check `/api/health`, then authorized Lambda logs.
- AgentCore fails: invoke the harness separately with the official model.
- **Never** automate `cdk destroy`, force-delete, or stack recreation.
- Original stack uses S3 removal policy DESTROY; stack deletion could lose
  event input and generated outputs.
- The local `.deploy/` folder contains outputs, not credentials.

## Acceptance checklist

- [ ] Correct official team account, AWS role and region
- [ ] CDK stack deployed without errors
- [ ] CloudFront homepage and /api/health reachable without login
- [ ] AgentCore independently invoked successfully (real, not mock)
- [ ] Video frames actually processed and output MP4 verified
- [ ] Official data and inferred metrics visibly distinguished
- [ ] Private GitHub repo and CloudFront URL submitted on time
