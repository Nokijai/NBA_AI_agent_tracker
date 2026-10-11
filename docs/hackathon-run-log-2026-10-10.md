# Team36 execution log — 2026-10-10

This log records commands, observed results, blockers, and the next corrective action. It excludes credentials, presigned URLs, official footage, and private media. Times are Hong Kong/Beijing time (UTC+8).

## Step 1 — Verify source and target account (about 11:48)

- `git ls-remote origin refs/heads/main` returned `2ee1f316ebdf9ad23c2663031fe0ba3f39ba0fee`; local `HEAD` and cached `origin/main` match. Working tree was clean before this log was added.
- `aws sts get-caller-identity --profile nba --region us-east-1` returned the assigned participant role in account ending `0427`. The user confirmed the full account ID against the official Team Portal.
- `EXPECTED_AWS_ACCOUNT_ID=… AWS_PROFILE=nba AWS_REGION=us-east-1 bash scripts/preflight.sh` passed. `CDKToolkit` and `BroadcastCodeStack` are both `CREATE_COMPLETE`.
- **Analysis:** The current credentials point to the confirmed team account and the existing infrastructure stack is present. `CREATE_COMPLETE` does not prove the new worker pipeline is deployed or functioning.
- **Next action:** Prepare the worker image, inspect the CDK change set, then verify the live application in this account.

## Step 2 — Inspect worker build prerequisites (about 11:49)

- `services/worker/models/yolov8s.onnx` is absent. The Dockerfile explicitly requires it during image build.
- Docker Desktop was initially stopped. It was started, and `docker info` now reports server version `28.3.3`.
- **Analysis:** A deployment of the new CDK worker would fail while the ONNX file is absent. Docker availability is resolved.
- **Next action:** Generate the model from the repo's export script, verify the resulting file, and run a local image build before touching AWS.

## Step 3 — Inspect the current cloud deployment (about 11:50)

- Installed locked npm dependencies (`npm ci`) and confirmed `npm run build` passes. The install reported one high-severity dependency advisory; package and impact still need triage.
- Read the existing stack: `BroadcastCodeStack` is `CREATE_COMPLETE` and already contains the vision worker Lambda, Step Functions state machine, job API resources, and CloudFront. `/api/health` returned the expected JSON.
- Found two existing `runs/` jobs. Both had finished `normalize` and `segments` and were running `track` when inspected. No new job was started.
- **Analysis:** The README's statement that the current source has not been deployed is stale. Infrastructure and API health are live, while the two processing runs are still in progress. A health response does not establish a completed video result.
- **Next action:** Allow those existing runs to progress and inspect their results before uploading or starting any additional clip. Avoid CDK changes while the team's jobs are active.

## Step 4 — Recheck GitHub and inspect completed runs (about 12:37)

- Remote `main` advanced to `505c926` (`perf(worker): detect every 2nd frame, interpolate boxes between detections`). Fetched and fast-forwarded the checkout without disturbing local edits.
- Both pre-existing jobs completed successfully. Each has a playable `video/mp4` review file and identity/homography JSON. No additional job was started.
- Job `0e6beddc…`: 202 track fragments, 39 classified as players, 26 of those numbered, zero human-confirmed, two court anchors, mean cross-anchor drift 0.77 ft, review MP4 about 30 MB.
- Job `306a9d01…`: 197 track fragments, 34 classified as players, 27 of those numbered, zero human-confirmed, two court anchors, mean cross-anchor drift 0.52 ft, review MP4 about 39 MB.
- **Analysis:** Stages 1–5 have run in the team account and produced review assets. Track fragments are not unique players, and these counts do not measure identity accuracy. The remaining visible output is still a review video, not the tactical/storytelling deliverable.
- **Next action:** Use these runs as the baseline; build identity correction and evidence-linked event/story output after the deployment safety issue is addressed.

## Step 5 — Restrict public run artifacts (about 12:40)

- Found that the deployed CloudFront `runs/*` behavior routes the whole artifact prefix to the private upload bucket. That prefix includes internal metadata, normalized footage, and a Step Functions task token while a job waits for human input.
- Narrowed the CDK behavior to `debug.mp4`, `identities.json`, `homography.json`, and keyframe JPGs. `npm run build` and offline `cdk synth` passed; synthesized path patterns match the intended allowlist.
- **Analysis:** The change is ready for a CloudFormation diff and deployment. It has not yet changed the live distribution; the current public `runs/*` route remains in place until deployment.
- **Next action:** Recover the local ONNX model needed for CDK asset bundling, run a no-change-set diff, then deploy the CloudFront change if it preserves existing resources.

## Step 6 — Recover worker model (completed, about 12:49)

- A fresh `ultralytics` installation stalled on repeated PyPI timeouts and produced no ONNX file. The first ECR pull ended with an unexpected EOF.
- The second ECR pull succeeded. Copied `yolov8s.onnx` (45,061,220 bytes) from the deployed Team36 worker image to the ignored local `services/worker/models/` directory. Temporary ECR Docker credentials were removed.
- Remote `main` advanced first to `505c926` and then to `f3aef5c` with worker performance and ONNX threading fixes. Fast-forwarded both commits. Compared deployed worker files with local files; after the second update, the synthesized Docker asset ID exactly matched the deployed ECR image tag.
- Reverted a local export-script change that would have forced an unnecessary worker rebuild. The model is available locally from the deployed image.
- **Analysis:** The worker remains unchanged by the upcoming CDK update, avoiding disruption to the proven video pipeline.

## Step 7 — Deploy and verify artifact access restriction (about 13:05)

- `cdk diff --no-change-set` showed an in-place CloudFront behavior change and an API Lambda package key change. The deployed `handler.py` was byte-for-byte identical to the repository source; the old asset ZIP also contained Python 3.12 and 3.14 `.pyc` cache files.
- Added CDK asset exclusions for `__pycache__` and `.pyc`. Verified the Lambda asset hash stays unchanged when `py_compile` generates a cache file locally.
- Deployed `BroadcastCodeStack` directly with CDK, without a website bucket sync. CloudFormation finished `UPDATE_COMPLETE`; `/api/health` still returned the expected JSON.
- CloudFront HEAD verification: `debug.mp4`, `identities.json`, `homography.json`, and a keyframe JPEG retain their expected content types. Internal `status.json`, `request.json`, `task_token.json`, and `normalized.mp4` now resolve only to the SPA HTML fallback (6,126 bytes), not to their S3 object contents.
- **Analysis:** The public artifact exposure is closed while the review UI can still load its required files. The fallback answers 200 with HTML for disallowed paths, which is a UI routing behavior, not access to the internal objects.
- **Next action:** Establish official data availability, then implement grounded events and a final annotated video using the working pipeline outputs.

## Step 8 — Identify the two clips against official game records (about 13:10)

- Read scorebugs and court markings from the two authorized local MP4s. The Amen clip shows HOU 60, DAL 63, Q3 7:40 to 7:25; the Flagg clip shows DAL 103, HOU 107, Q4 1:47 to 1:34.
- Matched the Amen clip to NBA game `0022500491` (Jan 3, 2026, Houston at Dallas). The official scorer's report records an Amen Thompson 13-foot made pull-up at Q3 7:25, changing the score to DAL 63–HOU 62. Source: https://statsdmz.nba.com/pdfs/20260103/20260103_HOUDAL_book.pdf, play-by-play page 15 (PDF index 14).
- Matched the Flagg clip to NBA game `0022500701` (Jan 31, 2026, Dallas at Houston). The official report records Cooper Flagg's made driving finger-roll at Q4 1:34, changing the score to HOU 107–DAL 105. Source: https://statsdmz.nba.com/pdfs/20260131/20260131_DALHOU_book.pdf, play-by-play page 19 (PDF index 18).
- Direct programmatic requests to the NBA live-data CDN returned HTTP 403. The official NBA.com pages and gamebook PDFs were readable through web research, so the event matching above was done manually against both video scorebugs and official play-by-play. No automated feed access is claimed.
- NBA's own Inside the Game glossary describes xFG, gravity, and leverage as measures based on pose/defensive tracking and proprietary models. The official gamebooks do not include these per-possession values. No values have been invented.
- **Analysis:** We now have strong provenance for one scoring event in each training clip, sufficient for honest event cards. Automated arbitrary-game ingestion and official advanced metrics remain unproven.
- **Next action:** Render two local event-led videos using the existing analysis contract, inspect visual timing, and keep footage and sidecars out of Git.

## Step 9 — Render and refine the two event clips (about 13:20)

- Created local, ignored `.local/verified-amen-analysis.json` and `.local/verified-flagg-analysis.json` with the two source URLs, game IDs, manual video alignment notes, and official event descriptions. These files contain no raw video.
- The existing renderer failed because the system Python lacks `cv2`. Added an FFmpeg text-render fallback that retains source audio and chooses an available H.264 encoder. This Mac's FFmpeg lacks `libx264`; `libopenh264` succeeded.
- Rendered `.local/verified-amen-overlay.mp4` and `.local/verified-flagg-overlay.mp4`. Both are 1920×1080 H.264/AAC with durations matching the originals; a frame inspection found the original scorebug was obscured by bottom commentary in the first cut.
- Moved narration above the play and delayed result cards until after the basket. Updated both OpenCV and FFmpeg paths, then rendered again. The original scorebugs remain visible in the inspected final frames.
- **Analysis:** This is a source-backed, locally rendered vertical slice, not an automated tactical analysis or official xFG/gravity/leverage computation. Manual timing and observed-action labels need human review before any public presentation.
- **Next action:** Agree with the web/API owner on exposing source URLs and review status in the analysis contract; then automate scorebug-to-PBP alignment and stage the event/story renderer after identity review.

## Step 10 — Integrate the unmerged stages 6–12 branch (about 13:45)

- Compared all remote feature branches with `origin/main`. `feat/stages-6-12` is the only unmerged `feat/*` branch; its tip is `de24996` and it contains stages 6–12 plus roster-name filling. The deploy-foundation, hackathon-deployment-foundation, infra-pipeline, and worker-vision branches are ancestors of main.
- Git auto-merged the source trees without textual conflict. Inspection found a semantic conflict: the feature branch reintroduced the broad `runs/*` CloudFront behavior, which would expose internal status/request/task-token objects again. The feature also needs public delivery for `final.mp4`, `captions.vtt`, `poster.jpg`, and `analysis.json`.
- Integrated onto an isolated `codex/merge-stages-6-12` branch. Kept the four existing review patterns and added those four exact output patterns, all with the same read-only review behavior; no broad `runs/*` pattern remains in the synthesized distribution.
- `npm run build`, `cdk synth BroadcastCodeStack --profile nba --quiet`, `git diff --check`, and Python bytecode compilation of the new stages passed. Targeted pytest could not run because this host's Python has no `pytest` module. The original shared `feat/stages-6-12` branch and live AWS stack have not been changed.
- **Analysis:** The merge conflict is resolved in a review branch, with the artifact exposure guard preserved and final pipeline outputs reachable. This is not a production deployment; the new stages still need tests and an end-to-end run in the approved team account.
- **Next action:** Open a PR from the integration branch, inspect CI and code review feedback, then ask before deploying these new stages to the live stack.

## Step 11 — Diagnose GitHub connectivity and verify the integration PR (about 13:55)

- `gh auth status` confirms the existing GitHub account is active with repo scope. Read-only requests to `github.com` and `api.github.com` returned HTTP 200; `gh api rate_limit` reported 4,999 of 5,000 core requests remaining, and `git ls-remote` succeeded.
- One earlier `gh pr view` call returned a transient `error connecting to api.github.com`; repeating the API and Git checks succeeded. This indicates a temporary API/network failure rather than invalid credentials. The default local sandbox also blocks network calls unless the command is run with elevated network permission.
- Opened PR #5 from `codex/merge-stages-6-12`. GitHub reports it mergeable and the `Offline code checks` workflow passed. The workflow installs worker requirements and runs Python `unittest`; the local pytest command had failed only because pytest is not installed here.
- **Analysis:** GitHub access is currently healthy through the existing authenticated CLI. No credential reset or token change is warranted. The integration is ready for code review, but CI does not replace an AWS end-to-end run.
- **Next action:** Review PR #5's new event, data, metrics, storyboard, voice, and publish stages; only then deploy and run an authorized sample through the full pipeline.

## Step 12 — Deploy merged stages 6–12 to Team36 AWS (about 14:20–14:28)

- Confirmed local `main` was clean at merge commit `1795642` (PR #5). Read-only preflight passed for account `342118740427`, `NBAHackathonParticipantRole`, and `us-east-1`; `CDKToolkit` was `CREATE_COMPLETE` and the application stack was `UPDATE_COMPLETE` before deployment.
- `npm ci`, TypeScript build, and API handler bytecode compilation passed. npm reported one high-severity dependency advisory; it was not automatically changed during deployment.
- CDK diff contained in-place updates to the vision worker Lambda image, API Lambda package, and CloudFront cache behaviors; it showed no resource additions or deletions. The worker image built successfully with the local ONNX model and was pushed to the Team36 ECR asset repository.
- CloudFormation finished `UPDATE_COMPLETE` at `2026-10-10T06:22:32Z`. Site files (`index.html`, `pipeline.js`, `styles.css`) were synced to the dedicated site bucket. CloudFront invalidation `I7T6MGHG3QTTOMGFJ48MZGE1PN` reached `Completed`; distribution `E5FA8NF2H39IH` reports `Deployed`.
- Public verification passed for the homepage and `/api/health` (`status: ok`). Synthesized CloudFront routes retain only the specific review/output artifact patterns; there is no broad `runs/*` route.
- Found that `scripts/deploy.sh` uses `mapfile`, which is unavailable in the host's macOS Bash 3.2. To avoid a post-deploy script failure, performed the same bounded site-bucket sync, invalidation, and verification commands directly. The temporary script edit was reverted; no deploy-script edit was retained. The deployment script portability issue remains for a follow-up fix.
- **Analysis:** The merged source and web/API health are deployed and verified. Health checks do not establish AgentCore storyboard invocation, Polly synthesis, a full Step Functions run, final MP4 generation, or player playback. No new video job was started, and no official footage was uploaded.
- **Next action:** Fix the Bash 3.2 portability issue in a follow-up PR; then run one approved training clip with provenance-backed official data and inspect the complete output and artifact access rules end to end.

## Step 13 — Verify the full pipeline and delivery fixes (about 16:45–17:11)

- Read-only STS and CloudFormation checks confirmed account `342118740427`, the participant role, `us-east-1`, and `BroadcastCodeStack` in `UPDATE_COMPLETE`. GitHub confirmed the canonical repository is private, `main` was current, and PRs #6 and #7 passed the `Offline code checks` workflow before merging.
- An existing Team36 execution completed all stages at 16:45 and produced `analysis.json`, `final.mp4`, `captions.vtt`, and `poster.jpg`. The job API returned `publish/completed`; the first MP4 played in the browser. This disproved the earlier statement that no complete run existed.
- PR #6 preserved broadcast audio for future normalization/rendering, changed WebVTT to `text/vtt`, labelled scorebug OCR as estimated, hid unconfirmed player names and player-linked official stats from story facts, cleared stale waiting messages, and repaired the macOS Bash 3.2 deploy script. A synthetic clip produced a 2-second H.264/AAC video with source audio plus narration. The deployed code passed 37 worker tests in the ARM64 image; the CDK diff only replaced the VisionWorker image. The deploy script completed CDK, site sync, invalidation, and homepage/API health checks.
- The first post-deploy storyboard rerun failed because the agent's second answer still put 10 words in a 3-second beat. PR #7 added a conservative fallback that leaves that beat's narration empty after retry; unsupported numbers are scrubbed and invalid timing still fails validation. It passed 37 worker tests and updated only the VisionWorker image.
- The corrected rerun succeeded at 17:10. The new `analysis.json` records `agentcore_harness`, five beats, and `score_change` as `estimated` with OCR detail. CloudFront returned MP4, JSON, JPEG, and `text/vtt` with expected content types. Browser playback advanced from about 1 to 5.7 seconds without a media error; names shown in the new video were replaced by uncertain team/jersey labels.
- Live CloudFront paths contain only the listed review/output assets plus `/api/*`; the upload bucket has all four S3 Public Access Block settings enabled. Allowlisted results are still publicly readable by anyone with their UUID URL, as needed for the current public viewer.
- **Remaining evidence gap:** The completed job used video-derived estimates and did not upload official advanced metrics. Tactical events and jersey identities have not been independently human-confirmed. The source-audio change was verified on synthetic media; this rerun began at `storyboard`, so its `normalized.mp4` predates that change. `npm audit` still reports a high-severity `brace-expansion` advisory bundled in `aws-cdk-lib`; `npm audit fix --package-lock-only` could not update the bundle automatically.

## Step 14 — Full deployed regression with audio (about 17:19–17:28)

- Reused a second already-authorized Team36 job, `7c1b6cf9-620a-410e-a5ff-7b2d07bd40db`, and reran it from `normalize` without a new upload. Its two existing court-point anchors (five and four landmarks) were submitted once through `PUT /api/jobs/{id}/court-points` when Step Functions reached the normal wait gate.
- The job passed normalize, segments, track, court, identify, review render, events, data join, metrics, AgentCore storyboard, Polly voice, render, and publish. The API reported `publish/completed` with no error; the published analysis reports `agentcore_harness`, five beats, and OCR score changes as `estimated`.
- Read-only FFprobe checks over short-lived internal S3 URLs found H.264/AAC streams in the input (22.89 s), normalized video (22.90 s), and final video (25.90 s including the three-second end card). This confirms the source audio stream survives normalization and the final output has AAC; it does not measure the perceived balance of source sound against narration.
- CloudFront returned 200 with `video/mp4` for the final file, `text/vtt; charset=utf-8` for captions, and `image/jpeg` for the poster. The updated public page showed the completed job and the browser video advanced from 0 to 2.37 seconds without a media error.
- **Remaining content gate:** This job still lacks uploaded official advanced metrics and human confirmation of inferred tactical actions and jersey identities. A successful technical pipeline does not validate those basketball claims.
