# PLAN — Processing an NBA Possession Video

> Goal: **one ~24s broadcast possession clip + deep-court data in → a broadcast-quality, data-annotated video + interactive web page out**, served via CloudFront, orchestrated by an agent on Bedrock AgentCore, all infra in CDK (us-east-1, CPU only).

---

## 0. Design principles (derived from the scoring)

| Scoring signal | What it means for the design |
| --- | --- |
| Visual & storytelling = 40% of final, UX/UI = 25 of prelim | Few, well-timed overlays that *explain* a tactical choice. Max 2–3 elements on screen at once. |
| Data accuracy = 30 prelim / 15 final | Player names/numbers/teams must be right. Every number on screen traced to the official data. Human-in-the-loop correction is allowed and wise. |
| Implementation depth = 18 final | Do more than "call API + show result": tracking, homography, derived metrics (spacing, defender distance, collapse, points-over-expected). |
| Machine score = 35 prelim | Managed/serverless services, event-driven, IaC. Prefer Rekognition / MediaConvert / Step Functions / Polly over self-hosted equivalents. |
| Exam video arrives 18:00, 1.75h to adapt | The pipeline must be **generic and parameterized** — no hard-coded per-clip logic. Adaptation = config + light manual correction. |

---

## 1. Inputs (expected)

| Input | Notes / unknowns to confirm on the day |
| --- | --- |
| Possession video (~24s, single broadcast camera, may contain cuts/replays) | Check fps, resolution, scorebug presence, whether replays are included |
| Deep-court data | From NBA.com (official site). Catalog and extraction code below (§1.1–1.4, `data_extraction/`) |
| Draw result (Rockets / Mavericks) | Must be labeled in the output (rule) |

Everything is normalized into **one `possession_data.json`** (built by `data_extraction/build_possession.py`), so nothing downstream depends on the raw NBA.com formats.

### 1.1 The three "深度赛场" stats (NBA × AWS *Inside the Game*, 2025-26+)

| Stat | What it is (official definition) | Granularity we can get | Where |
| --- | --- | --- | --- |
| **xFG% / Shot Difficulty** | Probability an *average* player makes this exact shot. Features from 1s before the release: shot distance, body/head orientation, speed, velocity to rim, hang time; defender hand-to-ball distance, contest height, sight-line blocking, contact, pressure. Excludes shot clock, player identity, score. Separate jump-shot and rim models | Season: `FG%+` (FG% − xFG%), `MADE xFG%`, `MISS xFG%`, `MIN xFG% MADE` (hardest make), 2PT/3PT xFG%. **Per shot:** `inside-the-game/video-detail?GameID&PlayerID` page | nba.com/inside-the-game/shot-difficulty, loaded client-side → `discover_inside_the_game.py` |
| **Gravity** | Defensive pressure a player draws **above expected** (Defensive Pressure Score actual − expected), frame-by-frame, scaled −100…100. 0 = league avg, >80 off-ball = defense reacts before he touches it, >90 = bends the defense | Season, per player: overall + **on-ball/off-ball × perimeter (>20ft)/interior** gravity and frames | `stats.nba.com/stats/gravityleaders` (nba_api `GravityLeaders`) |
| **Leverage** (= the "胜负影响率" in the briefing) | Change in win probability vs the opposite outcome (a make is compared with a miss + defensive rebound). 1.0 ≈ +10% win prob. Credit spread across all 10 players using xFG% + Defensive Pressure; harder shots get more credit | Season, per player: TOT / OFF / DEF / SHOT / CREATION / REB / TOV / ON-BALL-DEF leverage | nba.com/inside-the-game/player/leverage → discovery script |
| Defensive Pressure Score (DPS) | 0–1 pressure of every defender on every attacker per frame (7 sub-scores: distance, relative distance, passing lane, basket line, players between, speed diff, direction). Matchups = assignment that maximizes total pressure → **Defensive Box Score** | Published method (no per-frame data) | nba.com/news/understanding-defensive-pressure-score |
| Dunk Score | 55 tracking metrics per dunk: vertical, hang time, ball speed through rim, contest level, alley-oop/360/reverse flags | **Per dunk** in a game | `stats.nba.com/stats/dunkscoreleaders` |

### 1.2 Everything else NBA.com gives (by category)

| Category | Endpoints (nba_api names) | Granularity | Use in the video |
| --- | --- | --- | --- |
| Find the game / event | `LeagueGameFinder`, `PlayByPlayV3`, live CDN `playbyplay_<id>.json`, `VideoEvents` | per event | Match the clip to a game + event (scorebug teams/score/clock); live pbp has **possession owner, x/y, qualifiers, assist/steal/block ids** |
| Who's on court | `GameRotation` (stint in/out times), live `boxscore` (jersey #, position) | per stint | The exact 10 players → constrains jersey OCR to 10 candidates |
| Shot details | `ShotChartDetail` (game + player season), `ShotChartLeagueWide`, `LeagueDashPlayerShotLocations` | per shot / per zone | Shot zone, distance, **league avg FG% from that zone**, shooter's season heat map |
| Shooting context | `PlayerDashPtShots` (closest-defender 0-2/2-4/4-6/6+ ft, dribbles, shot clock, touch time), `LeagueDashPtStats` CatchShoot / PullUpShot | per player season | "He shoots 41% when *wide open*, 29% when tight" — pair with our CV-measured defender distance |
| Tracking | `LeagueDashPtStats` Drives, Passing, Possessions (touches, sec/touch), PaintTouch, PostTouch, ElbowTouch, SpeedDistance, Defense, Rebounding; `BoxScorePlayerTrackV3` | season / game | Player tendency cards (e.g. "drives 18×/game, passes out 42%") |
| Play types | `SynergyPlayTypes` (11 types × offense/defense × player/team: PPP, percentile, frequency) | season | Name the action: "P&R ball-handler — 1.08 PPP, 85th pct" |
| Matchups | `BoxScoreMatchupsV3`, `LeagueSeasonMatchups`, `BoxScoreDefensiveV2` | game / season | Who guarded whom tonight + FG allowed → validates our CV defender assignment |
| Hustle | `BoxScoreHustleV2`, `LeagueHustleStatsPlayer` | game / season | Credit the screener: screen assists, deflections, contests |
| Box scores | Traditional/Advanced/Misc/Scoring/Usage/FourFactors V3, `BoxScoreSummaryV3` | game | Running line "5/7 tonight", USG%, TS% |
| Win probability | `WinProbabilityPBP` (may be empty for new seasons → use Leverage instead) | per event | Win-prob swing bar |
| Season tables | `LeagueDashPlayerStats` / `LeagueDashTeamStats` (Base/Advanced/Misc/Scoring/Usage/Defense/Opponent), `PlayerEstimatedMetrics` | season | Ranks and percentiles for context |
| Assets | `cdn.nba.com/headshots/nba/latest/1040x760/<pid>.png`, `cdn.nba.com/logos/nba/<tid>/primary/L/logo.svg` | — | Player cards, lower thirds |

**Network constraint:** stats.nba.com / cdn.nba.com block VPN, datacenter and AWS IPs (verified: Akamai 403 from a Singapore VPN). So **extract from a normal connection, then `aws s3 sync` into the team bucket**. The agent reads from S3, not NBA.com. Do the extraction the moment the training video is assigned. For the exam video at 18:00, extraction takes about 5 minutes: run it right away from a phone hotspot.

### 1.3 What to show to stand out ("a unique understanding of the game")

Most teams will paste xFG% and gravity as numbers. We pair **official numbers with what our CV measured in this very possession**, and turn the official *methods* into visuals:

| # | Story | Data combo | Visual |
| --- | --- | --- | --- |
| 1 | **"Gravity, visible"**: official gravity says he draws attention. We *show* the defenders pulling toward him in this possession | `GravityLeaders` off/on-ball × perimeter/interior + our CV defender shift (expected vs actual attention) | Rings sized by gravity score, tethers to the defenders he pulls, ghost dots where they "should" be |
| 2 | **Live pressure meter (our re-implementation of DPS)**: we compute NBA's published 7-subscore Defensive Pressure Score from broadcast-video court coordinates. Matchups come from the Hungarian algorithm (max total pressure) | Our CV coords + published DPS method; validated against `BoxScoreMatchupsV3` | Color of each defender's link line = pressure 0–1. Help defender lights up when he leaves his man |
| 3 | **Decision value: why pass instead of shoot** | Ball-handler's pull-up eFG + closest-defender split at *his measured distance* vs receiver's catch-&-shoot eFG + *his* defender distance | Freeze-frame split: "Shoot here: ~34% / Pass: ~46%" with arrow to the open man |
| 4 | **Shot difficulty vs shot maker** | Per-shot xFG% + shooter's FG%+ and MIN xFG% MADE + league zone FG% | Gauge: "xFG 24% · league 36% from here · he beats expectation +6.1%" |
| 5 | **Leverage / win-prob swing**: the stakes | Leverage (season) + win-prob before/after | Thin win-probability bar that moves at the make |
| 6 | **Name the play** | Synergy play type (PPP, percentile) for player and the defense's allowed PPP | Small tag "PICK & ROLL · 1.08 PPP (85th pct)" |
| 7 | **Tonight's form + hot zone** | Running in-game stats from pbp + season shot chart at that spot | "5/7 tonight" chip + mini heat map |
| 8 | **Credit the invisible work** | Screen assists, deflections (hustle), matchup FG allowed | Highlight the screener: "his 4th screen assist tonight" |

Rule: **at most 2 data elements per beat**, and every number must tie to something visible on the court. That avoids the "喧宾夺主" (data drowning out the play) problem the NBA speaker warned about.

### 1.4 Extraction code (`data_extraction/`)

| Script | Does |
| --- | --- |
| `extract_game.py --team HOU --date YYYY-MM-DD` | Finds the game; pulls all box scores (11 families), pbp V3 + live pbp/box, rotation, shot chart, win prob, dunks, headshots/logos; `--video` adds per-shot video URLs |
| `extract_season.py --game-id <id>` | League tables (gravity, dunk score, 6 player + 4 team measure types, 12 tracking measures × player/team, 6 defend categories, hustle, shot locations, 44 synergy tables) + per-player profiles for everyone who played (closest-defender/dribble/shot-clock splits, season shot chart, season matchups) |
| `discover_inside_the_game.py` | Headless Chromium opens the Inside-the-Game pages, captures every JSON response (xFG%, leverage, per-shot video-detail) + `index.json` of endpoints/fields |
| `build_possession.py --game-id <id> --period 4 --clock 2:14` | Slices the possession by the live-pbp possession owner, gets the 10 players on court, running stats, shot zone vs league and season, win prob, tonight's primary defenders, captured ITG records, and the season profile for each player → `possession_data.json` |

Each output folder has a `manifest.json` (dataset → rows, columns): the inventory of what's available.

---

## 2. Processing pipeline

```
S3 upload ──► EventBridge ──► Step Functions (state machine)
                                   │
   AgentCore agent (Strands) ◄─────┤  agent plans, calls tools, reviews results,
   (tools exposed via Gateway)     │  writes the story; Step Functions does heavy lifting
                                   ▼
 1 Normalize → 2 Shot segment → 3 Detect+Track → 4 Identify → 5 Court map
 → 6 Events → 7 Data join → 8 Derived metrics → 9 Storyboard (LLM)
 → 10 Voice (Polly) → 11 Render (ffmpeg) → 12 Package (MediaConvert HLS) → S3/CloudFront
```

### Stage 1 — Normalize
- `ffprobe` metadata; transcode to constant 30 fps, 1280×720 (keep a 1080p master for final render).
- Service: Lambda (ffmpeg layer) or MediaConvert.
- Output: `normalized.mp4`, `meta.json`.

### Stage 2 — Shot / scene segmentation
- Detect camera cuts (ffmpeg `scdet` or Rekognition Segment Detection — managed, scores better).
- Tag each segment: `live_wide` / `closeup` / `replay`. Only `live_wide` gets full tracking overlays; closeups get name tags + text cards only.
- Output: `segments.json`.

### Stage 3 — Player detection & tracking (CPU)
- Sample frames (full fps for tracking, ~3 fps for VLM).
- **Primary:** Rekognition `DetectLabels` (Person boxes) per frame → our own tracker (IoU + Kalman, ByteTrack-style) in Python on Fargate/Lambda.
- **Fallback:** YOLOv8n ONNX on CPU (Fargate) if Rekognition boxes are too sparse on small/occluded players.
- Filter out refs/bench/crowd: court-region mask + jersey color.
- Ball: VLM-assisted per keyframe ("which player has the ball?") + interpolation; don't over-invest in pixel-level ball tracking.
- Output: `tracks.json` — `{track_id, frames:[{t, bbox}]}`.

### Stage 4 — Identity (most important for accuracy score)
- **Team:** k-means on jersey HSV colors per track → team A / team B / ref.
- **Number:** Rekognition `DetectText` on torso crops + Qwen3-VL on best crops; **vote across the whole track** (not per frame).
- Map (team, number) → roster name. **Candidates are only the 10 players on court** (from `GameRotation` + live box jersey numbers in `possession_data.json`), which turns OCR into a 5-way choice per team.
- **Human-in-the-loop:** web UI page to confirm/fix track→player mapping (5 min of work for the exam clip, saves the accuracy score).
- Output: `identities.json` — `{track_id → player_id, name, number, team, confidence}`.

### Stage 5 — Court mapping (homography)
- Find ≥4 court landmarks (paint corners, FT line ends, 3pt arc/baseline intersections, half-court).
- Pragmatic approach: **click 4+ points on 1 keyframe per segment in the UI**, then propagate across frames with feature tracking (ORB + RANSAC on court lines) for camera pans. Auto-detection is a stretch goal.
- Project each player's foot point (bbox bottom-center) → court (x, y) in feet.
- Output: `court_positions.json` — per frame, per player court coords. Enables minimap + all spatial metrics.

### Stage 6 — Event timeline
- Qwen3-VL / Claude Sonnet 4.6 on sampled keyframes → JSON events: `screen`, `drive`, `pass`, `cut`, `help_rotation`, `shot`, `rebound`.
- Scorebug OCR (Rekognition `DetectText`) → game clock + shot clock per frame → precise sync with the official data.
- Cross-check VLM events with tracking geometry (e.g., "pass" = ball-holder change).
- Output: `events.json` — `{t, type, actors[], confidence}`.

### Stage 7 — Data join
- Scorebug OCR gives teams, score, period and clock. `LeagueGameFinder` + live pbp score/clock match then finds the game and event (`VideoEvents` URLs confirm it).
- `build_possession.py` (§1.4) is wrapped as a Lambda tool. It reads pre-extracted data from S3, since NBA.com blocks AWS IPs.
- Output: `possession_data.json`: possession actions, on-court 10, key shot + zone context, win prob, matchups, per-player season cards (gravity, leverage, xFG splits, tracking, synergy).

### Stage 8 — Derived metrics (our "depth" layer)
| Metric | How | Story it tells |
| --- | --- | --- |
| Closest-defender distance at release | court coords | Contest level |
| **Points over expected** | result − xFG% × shot value | "This was a 23% shot — and it went in." |
| Spacing (offense convex-hull area) | court coords | Floor spacing created by gravity |
| **Defensive collapse** | defender centroid shift toward ball/paint over 1–2s | Visualize gravity actually pulling defenders |
| Gravity lines | defenders' distance/orientation to high-gravity player | "3 defenders were watching him" |
| Open-space / open man | Voronoi on court coords | Why the pass went where it went |
| Decision delta | Ball-handler pull-up eFG × closest-defender split at *measured* distance vs receiver catch-&-shoot eFG × his split | "Why pass instead of shoot" |
| **Pressure (DPS re-implementation)** | NBA's published 7 sub-scores on our court coords, smoothed over ~0.5s, 25 pairs per frame | Live pressure meter; help defender leaving his man |
| **Matchups (Defensive Box Score-lite)** | Hungarian assignment maximizing total pressure per frame; compared with `BoxScoreMatchupsV3` | Who's guarding whom, switches, who got lost |
| **Observed vs official gravity** | Pressure drawn above a distance-only baseline in this clip vs season `GravityLeaders` | "Defense treated him like a 92-gravity player tonight" |

Output: `metrics.json` (time-series + key moments).

### Stage 9 — Storyboard (the agent's core reasoning)
- Claude Sonnet 4.6 receives: events + metrics + official data + roster (structured JSON only, no raw guessing).
- Produces `storyboard.json`: 4–6 **beats**, each with time range, the tactical point, which overlays to show, and a commentary line (CN and/or EN).
- **Validation step:** every number in the commentary must exist in `possession_data.json` / `metrics.json`; reject & regenerate otherwise. This is how we protect the accuracy score.
- Develop with a cheap model, switch to Sonnet 4.6 for final.

### Stage 10 — Voice (optional but high impact)
- Polly neural voice, SSML; use **speech marks** to get exact durations and fit lines into beat windows (adjust speed / trim text if too long).
- Label "AI-generated commentary" (rule requirement).

### Stage 11 — Render
- Python (OpenCV / Pillow / skia) draws overlay frames from `storyboard.json` + tracks → ffmpeg composites & muxes audio. Runs on Fargate (or Lambda if within 15 min / 10 GB).
- Slow-motion / freeze-frame at the key decision moment (ffmpeg `setpts`) — very effective for storytelling.

### Stage 12 — Package & publish
- MediaConvert → HLS + MP4 + poster thumbnail; WebVTT captions from commentary.
- Everything to S3 → CloudFront.

---

## 3. What the output video should show

Overlays are **timed to beats**, not always-on.

| Layer | When | Look |
| --- | --- | --- |
| Player name tags (name + #) | Whole clip, live wide shots; fade for off-ball players when not relevant | Small pill above head, team color, anchored to track |
| Ball-handler highlight | Continuous | Floor ring under feet |
| Gravity rings / lines | Beat where a star draws defenders | Ring sized by gravity value + lines to the defenders he pulls |
| Defensive collapse | Drive / paint touch | Defender arrows showing the shift, shaded collapse area |
| Passing / cutting arrows | Pass & cut beats | Animated curved arrows on the floor (homography-projected) |
| Open space | Right before the pass/shot | Colored floor patch (Voronoi cell) around the open man |
| Pressure links | Drive / help moments | Defender→attacker lines colored by our DPS (0–1); the help defender's line "snaps" to the ball |
| Play-type tag | Start of the action | "PICK & ROLL · 1.08 PPP (85th pct)" (Synergy) |
| Decision split | Freeze-frame at the pass | "Shoot ~34% vs Pass ~46%" + arrow to the open man |
| **xFG% gauge** | Shot release (freeze-frame) | Big readout: "xFG 23%" + closest defender distance + league zone FG% + shooter FG%+ |
| Result card | After the shot | Make/miss + points over expected + leverage / win-prob swing bar + "5/7 tonight" |
| Player card (pop-in) | First touch of a key player | Headshot, # , 2 numbers max (e.g. gravity + catch-&-shoot 3P%) |
| Minimap (top-down court) | Corner, toggleable | Dots for 10 players, ball path |
| Lower-third commentary / subtitles | Each beat | Synced with Polly voice |
| Labels | Persistent, subtle | "AI-generated commentary" + draw tag (Rockets/Mavericks) |
| End card | Final 3s | 3-line possession summary |

---

## 4. Artifacts (contract between stages — keep these stable)

```
s3://<bucket>/runs/<run_id>/
  meta.json              # video metadata, draw tag
  segments.json          # camera cuts, segment types
  tracks.json            # per-track bboxes
  identities.json        # track → player (with confidence, human-confirmed flag)
  homography.json        # per-segment/frame court transforms
  court_positions.json   # per-frame player court coords
  events.json            # tactical event timeline
  possession_data.json   # normalized official data for this possession
  metrics.json           # derived metrics
  storyboard.json        # beats, overlays, commentary
  voice.mp3 + speechmarks.json
  final.mp4, hls/, poster.jpg, captions.vtt
```

Any stage can be re-run from its input artifact → fast iteration during the 18:00–19:45 window (e.g., fix an identity and only re-run stages 8–12).

---

## 5. Web UI (served from CloudFront)

- Video player (HLS) with a **canvas overlay layer driven by the same JSON** → users can toggle layers (names / gravity / arrows / minimap) — interactive, not just a baked video.
- Beat timeline (chapters) — click to jump; side panel shows that beat's data card.
- Interactive minimap synced to playback.
- Admin/"agent" page: upload video + data, watch pipeline progress (Step Functions status), correct identities / homography points, trigger re-render, chat with the agent ("explain why he passed").
- Baked `final.mp4` also available (judges open link and it just plays).

---

## 6. AWS architecture mapping

| Concern | Service |
| --- | --- |
| Agent | **Bedrock AgentCore Runtime** (Strands agent), tools via AgentCore Gateway, optional AgentCore Memory |
| Models | Claude Sonnet 4.6 (`global.anthropic.claude-sonnet-4-6`) for reasoning/story; Qwen3-VL (`qwen.qwen3-vl-235b-a22b`) for frame understanding |
| Orchestration | Step Functions (+ EventBridge trigger on S3 upload) |
| Vision | Rekognition (labels, text, segment detection) |
| Compute | Lambda (light stages), ECS Fargate (tracking, render) |
| Media | MediaConvert (HLS packaging), ffmpeg |
| Voice | Polly (neural, speech marks) |
| State | DynamoDB (run status, identities), S3 (artifacts) |
| API | API Gateway + Lambda (UI ↔ agent / pipeline) |
| Delivery | CloudFront (UI + media), OAC to S3 |
| IaC | **CDK** (with `NBAHackathonParticipantBoundary` permissions boundary in `cdk.json`) |

---

## 7. Day-of schedule

| Time | Target |
| --- | --- |
| Before 08:20 / at draw | Run `data_extraction/` for the training clip's game from a non-VPN connection → `aws s3 sync` to the team bucket |
| 08:20–10:00 | **Skeleton end-to-end**: CDK stack (S3 + CloudFront + AgentCore + Step Functions), "draw one line of text on video" through the whole chain, submit URL once |
| 10:00–12:00 | Data adapter, stages 1–4 (normalize, segments, tracking, identity) on training clip |
| 13:15–16:15 | Stages 5–9 (homography, events, data join, metrics, storyboard) |
| 16:40–17:35 | Render polish, Polly, web UI layers, re-submit |
| 18:00–19:45 | Exam clip: read scorebug → `extract_game` + `extract_season --players-only` + `build_possession` (~5 min, hotspot) → sync to S3 → run pipeline → fix identities & court points in UI → review storyboard numbers → render → submit. Push code every milestone |
| 19:45–20:00 | Final checks: CloudFront link works in incognito, repo pushed, docs/demo video |

---

## 8. Risks & fallbacks

| Risk | Fallback |
| --- | --- |
| Tracking breaks on occlusion/camera pans | Track-level smoothing; manual track merge in UI; show tags only in beats where tracking is confident |
| Number OCR fails | VLM + roster prior + manual confirm |
| Homography unstable | Use minimap only for key frames; draw overlays in screen space instead of floor space |
| VLM hallucinates events | Cross-check with geometry; LLM may only cite numbers from data (validator) |
| Render too slow on Lambda | Move render to Fargate |
| Data format surprise | Adapter is the only place that changes |
| NBA.com blocks AWS / venue IP | Pre-extract and sync to S3; phone hotspot; `NBA_PROXY` |
| Inside-the-Game endpoint changes / per-shot xFG not available | Season xFG splits + league zone FG% + our own contest metrics; label the estimate clearly |
| SSO expiry (12h) | Re-login at lunch |
