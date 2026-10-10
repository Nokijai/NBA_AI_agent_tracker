"""Stage 11: final broadcast render — beat-timed overlays + AI voice-over + end card.

Floor graphics (ball ring, spacing hull, pressure links, paint) are drawn in court feet and
projected through each frame's homography, so they stay on the floor while the camera pans.
At most the current beat's overlays are shown (PLAN.md section 3: few, well-timed elements).
"""
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from services.worker.court import court_lines
from services.worker.segments import iter_frames
from services.worker.storyboard import trusted_name
from services.worker.voice import cues

END_CARD_S = 3.0
TEAM_COLORS = {"HOU": (206, 17, 65), "DAL": (0, 100, 177)}  # RGB primaries; others fall back below
FALLBACK = [(230, 120, 30), (40, 120, 220)]
font = lambda size: ImageFont.load_default(size=size)


def has_audio(path: Path) -> bool:
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                             "stream=index", "-of", "csv=p=0", str(path)], check=True,
                            capture_output=True, text=True)
    return bool(result.stdout.strip())


def mux_result(raw: Path, normalized: Path, voice: Path, final: Path, duration: float) -> None:
    """Generated commentary replaces the broadcast audio; the source sound is kept only when there is no narration."""
    narration = voice.exists()
    source_audio = not narration and has_audio(normalized)  # muted: the TV announcers would talk over our commentary
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(raw)]
    if source_audio:
        cmd += ["-i", str(normalized)]
    if narration:
        cmd += ["-i", str(voice)]
    cmd += ["-map", "0:v:0"]
    if source_audio or narration:
        filters = []
        if source_audio:
            filters.append(f"[1:a:0]volume={'0.28' if narration else '1'},apad,atrim=0:{duration:.3f}[bed]")
        if narration:
            idx = 2 if source_audio else 1
            filters.append(f"[{idx}:a:0]apad,atrim=0:{duration:.3f}[voice]")
        if source_audio and narration:
            filters.append("[bed][voice]amix=inputs=2:duration=longest:normalize=0[out]")
            audio_map = "[out]"
        else:
            audio_map = "[bed]" if source_audio else "[voice]"
        cmd += ["-filter_complex", ";".join(filters), "-map", audio_map, "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(final)]
    subprocess.run(cmd, check=True)


def team_color(team: str | None, teams: list[str]) -> tuple:
    if team in TEAM_COLORS:
        return TEAM_COLORS[team]
    return FALLBACK[teams.index(team) % 2] if team in teams else (200, 200, 200)


def floor_to_image(H: np.ndarray, pts) -> np.ndarray:
    return cv2.perspectiveTransform(np.float32(pts).reshape(1, -1, 2), np.linalg.inv(H))[0]


def pill(draw: ImageDraw.ImageDraw, xy, text: str, fill, size: int = 22, text_fill=(255, 255, 255)):
    f = font(size)
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=f)
    w, h = x1 - x0 + 18, y1 - y0 + 10
    x, y = xy[0] - w / 2, xy[1] - h
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h / 2, fill=fill + (230,))
    draw.text((x + 9 - x0, y + 5 - y0), text, font=f, fill=text_fill)


def wrap(draw, text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=f) > width and cur:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


class Scene:
    def __init__(self, run_dir: Path):
        load = lambda name: json.loads((run_dir / name).read_text())
        self.meta = load("meta.json")
        self.board = load("storyboard.json")
        spoken = load("speechmarks.json")["beats"] if (run_dir / "speechmarks.json").exists() else []
        self.cues = cues(self.board["beats"], spoken or [{} for _ in self.board["beats"]])
        self.ident = load("identities.json")["tracks"]
        self.homs = {int(k): np.array(v) for k, v in load("homography.json")["frames"].items()}
        self.metrics = load("metrics.json")
        self.positions = {f["f"]: f["players"] for f in load("court_positions.json")["frames"]}
        self.boxes = {}
        for t in load("tracks.json")["tracks"]:
            for fr in t["frames"]:
                self.boxes.setdefault(fr["f"], []).append((t["track_id"], fr["bbox"]))
        self.series = {r["f"]: r for r in self.metrics["series"]}
        self.teams = sorted({v["team"] for v in self.ident.values() if v.get("team")})
        self.shot = next((k for k in self.metrics["key_moments"] if k["type"] == "shot" and k.get("made")), None) or \
            next((k for k in self.metrics["key_moments"] if k["type"] == "shot"), None)

    def label(self, tid) -> str | None:
        v = self.ident.get(str(tid), {})
        if v.get("role") != "player" or not v.get("number"):
            return None
        return f"{v['team']}#{v['number']}"

    def beat(self, t: float) -> dict | None:
        return next((b for b in self.board["beats"] if b["start"] <= t < b["end"]), None)

    def caption(self, t: float) -> str:
        """Subtitle follows the voice (which can run late past its beat), not the beat window."""
        return next((text for start, end, text in reversed(self.cues) if start <= t < end), "")

    def sample(self, f: int) -> dict:
        return self.series.get(f - f % 3, {})


def draw_floor(img: np.ndarray, scene: Scene, f: int, beat: dict | None):
    """Floor-projected graphics on a translucent layer (OpenCV, in image pixels)."""
    H = scene.homs.get(f)
    if H is None or beat is None:
        return
    overlays, row = set(beat.get("overlays") or []), scene.sample(f)
    layer = img.copy()
    pos = {}
    for p in scene.positions.get(f, []):
        lab = scene.label(p["track_id"])
        if lab and p["in_bounds"]:
            pos[lab] = (p["x"], p["y"])
    bgr = lambda rgb: tuple(int(c) for c in rgb[::-1])
    offense = row.get("offense")
    if "spacing_hull" in overlays and offense:
        pts = np.float32([xy for lab, xy in pos.items() if lab.startswith(offense)])
        if len(pts) >= 3:
            hull = cv2.convexHull(pts).reshape(-1, 2)
            cv2.fillPoly(layer, [np.int32(floor_to_image(H, hull))], bgr(team_color(offense, scene.teams)))
    if "paint_count" in overlays:
        side = np.sign(scene.metrics["attacking_rim_x"].get(offense, 41.75) or 1)
        paint = [[side * 47, -8], [side * 28, -8], [side * 28, 8], [side * 47, 8]]
        cv2.fillPoly(layer, [np.int32(floor_to_image(H, paint))], (40, 200, 255))
    cv2.addWeighted(layer, 0.28, img, 0.72, 0, dst=img)
    if "pressure_links" in overlays:
        for att, dfn, p in row.get("matchups", []):
            if att in pos and dfn in pos:
                a, d = floor_to_image(H, [pos[att], pos[dfn]])
                color = (0, int(255 * (1 - p)), int(255 * min(1, 2 * p)))  # green (loose) -> red (tight)
                cv2.line(img, tuple(np.int32(a)), tuple(np.int32(d)), color, 3, cv2.LINE_AA)
    holder = row.get("holder")
    if ("ball_ring" in overlays or holder in (beat.get("focus") or [])) and holder in pos:
        x, y = pos[holder]
        ring = [[x + 1.6 * np.cos(a), y + 1.6 * np.sin(a)] for a in np.linspace(0, 2 * np.pi, 40)]
        cv2.polylines(img, [np.int32(floor_to_image(H, ring))], True, (0, 230, 255), 4, cv2.LINE_AA)


def minimap(scene: Scene, f: int, focus: set) -> Image.Image:
    scale = 4
    w, h = 94 * scale + 16, 50 * scale + 16
    mm = Image.new("RGBA", (w, h), (12, 16, 24, 190))
    d = ImageDraw.Draw(mm)
    to_px = lambda x, y: ((x + 47) * scale + 8, (y + 25) * scale + 8)
    for line in court_lines():
        d.line([to_px(*p) for p in line], fill=(200, 205, 215, 200), width=1)
    holder = scene.sample(f).get("holder")
    for p in scene.positions.get(f, []):
        v = scene.ident.get(str(p["track_id"]), {})
        if v.get("role") != "player" or not p["in_bounds"]:
            continue
        x, y = to_px(p["x"], p["y"])
        lab = scene.label(p["track_id"])
        r = 7 if lab in focus else 5
        d.ellipse([x - r, y - r, x + r, y + r], fill=team_color(v.get("team"), scene.teams) + (255,),
                  outline=(255, 230, 0, 255) if lab and lab == holder else (255, 255, 255, 160), width=2)
    return mm


def draw_ui(frame: np.ndarray, scene: Scene, f: int, t: float) -> np.ndarray:
    beat = scene.beat(t)
    draw_floor(frame, scene, f, beat)
    img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
    ui = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)
    W, Hh = img.size
    focus = set(beat.get("focus") or []) if beat else set()
    overlays = set(beat.get("overlays") or []) if beat else set()
    # name tags: focus players always, everyone numbered during a name_tags beat
    for tid, (x1, y1, x2, y2) in scene.boxes.get(f, []):
        lab = scene.label(tid)
        if not lab or not (lab in focus or "name_tags" in overlays):
            continue
        v = scene.ident[str(tid)]
        text = f"{v['name'].split()[-1].upper()} #{v['number']}" if trusted_name(v) else f"{v['team']} #{v['number']}?"
        pill(d, ((x1 + x2) / 2, y1 - 6), text, team_color(v["team"], scene.teams), 24 if lab in focus else 18)
    # persistent labels (rules: AI commentary + draw tag)
    draw_team = scene.meta.get("draw_team")
    badge = "COURTVISION  ·  AI-generated commentary · video estimates" + (f"  ·  Draw: {draw_team}" if draw_team else "")
    d.rounded_rectangle([24, 22, 40 + d.textlength(badge, font=font(20)), 56], radius=8, fill=(10, 12, 18, 200))
    d.text((32, 28), badge, font=font(20), fill=(255, 200, 120))
    ui.alpha_composite(minimap(scene, f, focus), (W - 94 * 4 - 40, 22))
    # subtitles above the broadcast scorebug, in sync with the voice-over
    f28 = font(30)
    lines = wrap(d, scene.caption(t), f28, int(W * 0.62))
    cy = int(Hh * 0.80) - 40 * len(lines)
    for line in lines:
        lw = d.textlength(line, font=f28)
        d.rounded_rectangle([W / 2 - lw / 2 - 14, cy - 4, W / 2 + lw / 2 + 14, cy + 38], radius=8, fill=(0, 0, 0, 170))
        d.text((W / 2 - lw / 2, cy), line, font=f28, fill=(255, 255, 255))
        cy += 44
    if beat:
        # beat card: tactical headline (+ legacy stat); skipped when the beat has neither
        x, y = 24, 70
        head = beat.get("headline", "")
        card_w = 560
        stat = beat.get("stat")
        card_h = 64 + (58 if stat else 0)
        if head or stat:
            d.rounded_rectangle([x, y, x + card_w, y + card_h], radius=14, fill=(10, 12, 18, 215))
            d.rectangle([x, y, x + 8, y + card_h], fill=(255, 122, 26, 255))
            d.text((x + 22, y + 16), head.upper(), font=font(30), fill=(255, 255, 255))
        if stat:
            label = stat.get("label", "") + ("" if stat.get("source") == "official" else "")
            d.text((x + 22, y + 66), f"{stat.get('value', '')}", font=font(30), fill=(255, 210, 90))
            d.text((x + 30 + d.textlength(str(stat.get("value", "")), font=font(30)), y + 74), label[:48],
                   font=font(18), fill=(190, 196, 210))
        if "shot_card" in overlays and scene.shot and abs(t - scene.shot["t"]) < 2.5:
            s = scene.shot
            rows = [("RESULT", "MADE" if s.get("made") else "SHOT")]
            if s.get("shot_distance_ft") is not None:
                rows.append(("SHOT DISTANCE (est.)", f"{s['shot_distance_ft']} ft"))
            if s.get("closest_defender_ft") is not None:
                rows.append((f"CLOSEST DEF {s.get('closest_defender', '')} (est.)", f"{s['closest_defender_ft']} ft"))
            bx, by = W - 420, 260
            d.rounded_rectangle([bx, by, bx + 390, by + 30 + 52 * len(rows)], radius=14, fill=(10, 12, 18, 220))
            for i, (k, v) in enumerate(rows):
                d.text((bx + 18, by + 16 + 52 * i), k, font=font(16), fill=(170, 178, 192))
                d.text((bx + 18, by + 34 + 52 * i), v, font=font(26), fill=(255, 255, 255))
    img.alpha_composite(ui)
    return cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)


def end_card(frame: np.ndarray, scene: Scene) -> np.ndarray:
    dark = (frame * 0.28).astype(np.uint8)
    img = Image.fromarray(cv2.cvtColor(dark, cv2.COLOR_BGR2RGB)).convert("RGBA")
    d = ImageDraw.Draw(img)
    W, H = img.size
    title = scene.board.get("title", "")
    d.text((W / 2 - d.textlength(title, font=font(54)) / 2, H * 0.28), title, font=font(54), fill=(255, 255, 255))
    for i, line in enumerate(scene.board.get("summary", [])[:3]):
        d.text((W / 2 - d.textlength(line, font=font(32)) / 2, H * 0.42 + 64 * i), line, font=font(32), fill=(255, 210, 150))
    note = "AI-generated commentary · player boxes, teams and distances are video estimates"
    d.text((W / 2 - d.textlength(note, font=font(20)) / 2, H * 0.82), note, font=font(20), fill=(170, 178, 192))
    return cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)


def run(run_dir: Path) -> dict:
    scene = Scene(run_dir)
    fps, w, h = scene.meta["fps"], scene.meta["width"], scene.meta["height"]
    raw = run_dir / "final_raw.mp4"
    writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    poster_t = scene.shot["t"] if scene.shot else scene.meta["duration"] / 2
    last = None
    for f, frame in enumerate(iter_frames(run_dir / "normalized.mp4")):
        out = draw_ui(frame, scene, f, f / fps)
        writer.write(out)
        if abs(f / fps - poster_t) < 0.5 / fps:
            cv2.imwrite(str(run_dir / "poster.jpg"), out, [cv2.IMWRITE_JPEG_QUALITY, 88])
        last = frame
    if last is not None:
        card = end_card(last, scene)
        for _ in range(int(END_CARD_S * fps)):
            writer.write(card)
        if not (run_dir / "poster.jpg").exists():
            cv2.imwrite(str(run_dir / "poster.jpg"), card)
    writer.release()
    mux_result(raw, run_dir / "normalized.mp4", run_dir / "voice.mp3", run_dir / "final.mp4",
               scene.meta["duration"] + END_CARD_S)
    raw.unlink()
    return {"final": "final.mp4", "poster": "poster.jpg", "end_card_s": END_CARD_S}
