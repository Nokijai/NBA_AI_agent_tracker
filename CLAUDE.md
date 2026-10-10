# Claude Code team guide

Read AGENTS.md, packages/contracts/analysis.schema.json and docs/architecture-v2.md first.

Primary ownership: frontend/ and agent/api/ (API work in agreement with the infrastructure owner).
The agent/ folder already contains a working *structured input acknowledgement* scaffold. It is NOT yet a basketball vision agent. Never present demo placeholders as detected plays.
Use the shared contracts before changing API response shapes. Retain /api/health, /api/upload-url and /api/analyze compatibility while migrating.
Coordinate infrastructure edits on separate branches; don't modify lib/broadcast-code-stack.ts and scripts/deploy.sh without agreement.
Run Python tests, TypeScript build and CDK synth on PRs. Avoid AWS deployment in CI.
