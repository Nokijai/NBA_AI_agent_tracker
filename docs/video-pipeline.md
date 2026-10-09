# Local video processing (offline)

Use video you have permission to process. These steps do not require AWS.

## 1. Extract real frames

    python3 services/video_pipeline/extract_frames.py --input ./authorized-test-video.mp4 --output-dir .local/frames --fps 1

Produces a manifest with timestamps and frame images. No player detection or sports analysis occurs here.

## 2. Render known annotations to MP4

    python3 -m pip install opencv-python-headless
    python3 services/video_pipeline/render_video.py --input ./authorized-test-video.mp4 --analysis fixtures/mock-analysis.json --output .local/annotated-demo.mp4

The supplied fixture is visibly stamped DEMO and is not NBA analysis. Real analysis must implement packages/contracts/analysis.schema.json. Bounding boxes are optional [x,y,width,height] normalized to [0,1]. FFmpeg preserves original audio when available.

## 3. Next pipeline stages

Player/ball detector and tracker -> grounded event timeline -> official metric join -> AgentCore tactical reasoning -> this renderer -> output S3 -> CloudFront viewer.

Current limitations: no automatic player recognition, tracking or tactics, no GPU orchestration, no cloud video job worker.
