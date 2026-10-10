"""Stage 12: package results as the shared contract (packages/contracts/analysis.schema.json)."""
import json
from pathlib import Path

SOURCE = {"official_scorebug_ocr": "estimated", "inferred_vlm": "inferred"}


def run(run_dir: Path) -> dict:
    load = lambda name: json.loads((run_dir / name).read_text())
    board, events, metrics = load("storyboard.json"), load("events.json"), load("metrics.json")
    run_id = run_dir.name
    out_events = [{"timestamp_seconds": round(e["t"], 2), "event_type": e["type"], "source": SOURCE.get(e["source"], "inferred"),
                   "source_detail": e.get("source"), "confidence": e.get("confidence"),
                   "player_id": e.get("actor"), "description": e.get("description", "")}
                  for e in events.get("events", [])]
    out_events += [{"timestamp_seconds": c["t"], "event_type": "score_change", "source": "estimated",
                    "source_detail": c.get("source", "scorebug_ocr"), "confidence": c["confidence"],
                    "player_id": None, "description": f"+{c['points']} {c.get('team') or ''}".strip()}
                   for c in events.get("score_changes", [])]
    overlays, commentary = [], []
    for b in board["beats"]:
        for kind in b.get("overlays", []):
            overlays.append({"start_time": b["start"], "end_time": b["end"], "type": kind, "label": b.get("headline", ""),
                             "player_id": (b.get("focus") or [None])[0], "confidence": None})
        if b.get("commentary"):
            commentary.append({"timestamp_seconds": b["start"], "text": b["commentary"], "source": "inferred"})
    doc = {
        "schema_version": "1.0", "job_id": run_id, "status": "completed", "is_demo": False,
        "events": sorted(out_events, key=lambda e: e["timestamp_seconds"]), "overlays": overlays, "commentary": commentary,
        "output_video_url": f"/runs/{run_id}/final.mp4",
        "title": board.get("title"), "summary": board.get("summary", []), "beats": board["beats"],
        "captions_url": f"/runs/{run_id}/captions.vtt", "poster_url": f"/runs/{run_id}/poster.jpg",
        "metrics_summary": metrics.get("summary"), "key_moments": metrics.get("key_moments"),
        "storyboard_engine": board.get("engine"),
    }
    (run_dir / "analysis.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    return doc
