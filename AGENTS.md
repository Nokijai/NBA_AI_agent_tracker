# CourtVision / NBA Hackathon — coding agent rules

- Canonical repository: Nokijai/NBA_AI_agent_tracker. Keep the existing CDK stack and pre-provisioned role assumptions.
- Two-person division: Codex owns CDK, deploy scripts, vision and renderer; Claude Code owns web, API. Agree on packages/contracts before cross-cutting edits.
- Never commit AWS access keys, Portal credentials, presigned URLs, sample material without redistribution rights, or official video.
- Do not claim basketball events, real player identities, probabilities or official statistics without evidence and provenance.
- Keep all AWS resources in the competition-approved region. The documented current configuration is us-east-1; verify against Portal.
- Do not assume IAM role creation is allowed. Never attempt security bypasses or probe event infrastructure.
- Deploy to the intended team account only after verifying STS account ID.
- Mock data must carry is_demo: true and never appear as real AI analysis.
- Maintain a working CloudFront/CDK/AgentCore vertical slice before adding optional AWS services.
- Prefer PRs with tests, no destructive migrations, no automatic CDK destroy.
