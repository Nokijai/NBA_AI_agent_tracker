"""Run pipeline stages locally: python -m services.worker.pipeline --video clip.mp4 --run-dir outputs/run1"""
import argparse
import importlib
import json
import time
from pathlib import Path

# Execution order. Court mapping runs before identity (team clustering needs the on-court filter).
STAGES = ["normalize", "segments", "track", "court", "identify", "events", "data_join", "metrics",
          "storyboard", "voice", "render", "publish"]


def run(video: Path | None, run_dir: Path, start: str = "normalize", stop: str = "publish",
        draw_team: str | None = None) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    timings = {}
    for name in STAGES[STAGES.index(start):STAGES.index(stop) + 1]:
        began = time.time()
        module = importlib.import_module(f"services.worker.{name}")
        if name == "normalize":
            module.run(video, run_dir, draw_team)
        else:
            module.run(run_dir)
        timings[name] = round(time.time() - began, 1)
        print(f"{name}: {timings[name]}s", flush=True)
    return timings


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video", type=Path)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--from", dest="start", default="normalize", choices=STAGES)
    p.add_argument("--to", dest="stop", default="publish", choices=STAGES)
    p.add_argument("--draw-team")
    a = p.parse_args()
    if a.start == "normalize" and not a.video:
        p.error("--video is required when starting at normalize")
    print(json.dumps(run(a.video, a.run_dir, a.start, a.stop, a.draw_team)))


if __name__ == "__main__":
    main()
