"""Run vision stages locally: python -m services.worker.pipeline --video clip.mp4 --run-dir outputs/run1"""
import argparse
import json
import time
from pathlib import Path

from services.worker import court, identify, normalize, segments, track

STAGES = ["normalize", "segments", "track", "court", "identify"]


def run(video: Path | None, run_dir: Path, start: str = "normalize", stop: str = "identify",
        draw_team: str | None = None) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    timings = {}
    for name in STAGES[STAGES.index(start):STAGES.index(stop) + 1]:
        began = time.time()
        if name == "normalize":
            normalize.run(video, run_dir, draw_team)
        elif name == "segments":
            segments.run(run_dir)
        elif name == "track":
            track.run(run_dir)
        elif name == "court":
            court.run(run_dir)
        else:
            identify.run(run_dir)
        timings[name] = round(time.time() - began, 1)
        print(f"{name}: {timings[name]}s", flush=True)
    return timings


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video", type=Path)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--from", dest="start", default="normalize", choices=STAGES)
    p.add_argument("--to", dest="stop", default="identify", choices=STAGES)
    p.add_argument("--draw-team")
    a = p.parse_args()
    if a.start == "normalize" and not a.video:
        p.error("--video is required when starting at normalize")
    print(json.dumps(run(a.video, a.run_dir, a.start, a.stop, a.draw_team)))


if __name__ == "__main__":
    main()
