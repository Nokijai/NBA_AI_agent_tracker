"""Stage 10: AI voice-over with Amazon Polly (neural) + WebVTT captions, fitted to beat windows."""
import json
import os
import subprocess
from html import escape
from pathlib import Path

VOICE = os.environ.get("POLLY_VOICE", "Matthew")
MAX_RATE = 125  # % speed-up before we accept running into the next beat


def vtt_time(t: float) -> str:
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:06.3f}"


def cues(beats: list[dict], spoken: list[dict]) -> list[tuple[float, float, str]]:
    """(start, end, text) per spoken line, timed to when the voice actually says it."""
    out = []
    for b, s in zip(beats, spoken):
        if b.get("commentary"):
            start = s.get("start", b["start"])
            out.append((start, max(b["end"], start + s.get("duration", 0)), b["commentary"]))
    return out


def captions(beats: list[dict], spoken: list[dict]) -> str:
    lines = ["WEBVTT", "", "NOTE AI-generated commentary", ""]
    for i, (start, end, text) in enumerate(cues(beats, spoken), 1):
        lines += [str(i), f"{vtt_time(start)} --> {vtt_time(end)}", text, ""]
    return "\n".join(lines)


def synth(client, text: str, rate: int, out: Path) -> float:
    """Synthesize SSML text at rate% to out (mp3); returns spoken duration in seconds."""
    ssml = f'<speak><prosody rate="{rate}%">{escape(text)}</prosody></speak>'
    audio = client.synthesize_speech(Text=ssml, TextType="ssml", VoiceId=VOICE, Engine="neural", OutputFormat="mp3")
    out.write_bytes(audio["AudioStream"].read())
    marks = client.synthesize_speech(Text=ssml, TextType="ssml", VoiceId=VOICE, Engine="neural",
                                     OutputFormat="json", SpeechMarkTypes=["sentence", "word"])
    words = [json.loads(line) for line in marks["AudioStream"].read().decode().splitlines() if line.strip()]
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                           check=True, capture_output=True, text=True).stdout
    return float(probe or (words[-1]["time"] / 1000 if words else 0))


def run(run_dir: Path, client=None) -> dict:
    import boto3
    client = client or boto3.client("polly", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    board = json.loads((run_dir / "storyboard.json").read_text())
    duration = json.loads((run_dir / "meta.json").read_text())["duration"]
    beats = board["beats"]
    parts, spoken, free_at = [], [], 0.0
    for i, b in enumerate(beats):
        text = str(b.get("commentary", "")).strip()
        if not text:
            spoken.append({"beat": i, "duration": 0})
            continue
        window = (beats[i + 1]["start"] if i + 1 < len(beats) else duration + 3) - b["start"]
        out = run_dir / f"voice_{i}.mp3"
        rate, length = 100, synth(client, text, 100, out)
        if length > window:  # speed up to fit, bounded so it stays natural
            rate = min(MAX_RATE, int(100 * length / window) + 3)
            length = synth(client, text, rate, out)
        start = max(b["start"], free_at)  # never talk over the previous line
        free_at = start + length + 0.15
        spoken.append({"beat": i, "start": round(start, 2), "duration": round(length, 2), "rate": rate,
                       "late_by_s": round(start - b["start"], 2)})
        parts.append((start, out))
    voice = run_dir / "voice.mp3"
    if parts:
        inputs = [arg for _, p in parts for arg in ("-i", str(p))]
        delays = "".join(f"[{k}]adelay={int(t * 1000)}|{int(t * 1000)}[a{k}];" for k, (t, _) in enumerate(parts))
        mix = "".join(f"[a{k}]" for k in range(len(parts))) + f"amix=inputs={len(parts)}:normalize=0[out]"
        subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", delays + mix, "-map", "[out]",
                        "-ac", "2", "-ar", "44100", "-b:a", "160k", str(voice)], check=True)
        for _, p in parts:
            p.unlink()
    (run_dir / "captions.vtt").write_text(captions(beats, spoken))
    doc = {"voice": VOICE, "engine": "polly-neural", "label": "AI-generated commentary", "beats": spoken,
           "file": "voice.mp3" if parts else None}
    (run_dir / "speechmarks.json").write_text(json.dumps(doc, indent=1))
    return doc
