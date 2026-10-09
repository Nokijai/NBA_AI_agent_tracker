# Repository engineering conventions (Codex)
- Real hackathon repo: Nokijai/NBA_AI_agent_tracker (private).
- Preserve AWS CDK, CloudFront delivery, approved AWS AgentCore, region and organizer-provided role.
- Never commit credentials or force-delete CloudFormation stacks.
- Keep a working local offline path and clearly mark mock responses.
- Distinguish official metrics, model estimates and inferred interpretations.
- User owns AWS / agent / vision; teammate owns frontend / backend.
- Agree on API payloads before modifying shared endpoints.
- Favor reversible PRs; do not overwrite previously working AWS infrastructure.
- Run TypeScript, shell syntax and Python syntax tests before merging.
