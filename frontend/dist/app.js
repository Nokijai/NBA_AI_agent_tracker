// CourtVision possession film: a scripted virtual camera plus a tracking HUD drawn from media/overlay.json
// (built by frontend/build_overlay.py). Everything drawn is a video estimate; see the "How it is drawn" section.
const FPS = 30, W = 1920, H = 1080;
const CUT = 530;                 // broadcast cuts to close-ups here; no overlays after it
const RELEASE = 428, SPLASH = 452; // shot frames, read off the footage
const RIM = [1256, 328];         // hand-placed rim position; the broadcast camera barely pans around the shot

// z = zoom, focus = "key" (follow #00) or a fixed point in video pixels, slow = playback rate (until `until`), cine = letterbox
const CHAPTERS = [
  { t: 0, title: "The set", line: "Dallas ball, 15 on the shot clock. Houston leads 44–40.", z: 1.08, focus: [960, 600] },
  { t: 1.6, title: "Watch #00", line: "Christie starts on the right side and cuts across. Off-ball perimeter gravity +6.0 this season: defenses follow him.", z: 1.55, focus: "key" },
  { t: 4.1, title: "Lost in traffic", line: "Bodies cross. The tracker drops him and the camera holds his path.", z: 1.2, focus: "key" },
  { t: 6.7, title: "The catch", line: "He comes back to the ball on the right wing. 40.4% from three this season, +4.5 above expected.", z: 1.6, focus: "key", cine: true },
  { t: 10, title: "Clock bleeds", line: "Five left. Christie puts it on the floor and drives left.", z: 1.35, focus: "key" },
  { t: 12.6, title: "Attack", line: "Defender on his hip, two seconds to beat.", z: 1.9, focus: "key", cine: true },
  { t: 13.9, title: "The shot", line: "Falling away with one second on the clock. His hardest make this season had an 18.5% expected FG.", z: 2.1, focus: "key", cine: true, slow: 0.35 },
  { t: 14.45, title: "In the air", line: "He is on the floor before it lands. The shot clock freezes at 0.4.", z: 1.3, focus: [1000, 600], cine: true, slow: 0.5, until: 15.3 },
  { t: 17.6, title: "Bang", line: "Christie hits the floor. The scorebug ticks to 43. Win impact +1.19 this season (NBA leverage).", z: 1.06, focus: [960, 540], off: true },
];
const FINAL_AT = 19.5;

const $ = (id) => document.getElementById(id);
const film = $("film"), stage = $("stage"), cam = $("cam"), hud = $("hud"), ctx = hud.getContext("2d");
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

let overlay = null, keyCenter = [];
let view = { x: 960, y: 600, z: 1, ox: 0, oy: 0 }, snap = true;
let chapterIndex = -1, lockedSince = 0, wasLocked = false, last = performance.now();

// ---------- data ----------
fetch("media/overlay.json")
  .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
  .then((data) => {
    overlay = data;
    keyCenter = smoothPath(data.key);
    const ids = new Set(data.frames.flat().map((b) => b[0]));
    const locked = data.key.slice(0, CUT).filter(Boolean).length;
    $("stat-tracks").textContent = ids.size;
    $("stat-lock").textContent = `${Math.round((100 * locked) / CUT)}%`;
    $("stat-lock").title = `${locked} of ${CUT} wide-angle frames`;
  })
  .catch(() => ($("readout-state").textContent = "OVERLAY UNAVAILABLE"));

// Key-player centre for the camera: fill gaps by linear interpolation, then a moving average.
function smoothPath(key) {
  const pts = key.map((b) => b && [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]);
  const known = pts.map((p, i) => (p ? i : -1)).filter((i) => i >= 0);
  const filled = pts.map((p, i) => {
    if (p) return p;
    const a = known.filter((k) => k < i).pop(), b = known.find((k) => k > i);
    if (a === undefined) return pts[b];
    if (b === undefined) return pts[a];
    const u = (i - a) / (b - a);
    return [pts[a][0] + (pts[b][0] - pts[a][0]) * u, pts[a][1] + (pts[b][1] - pts[a][1]) * u];
  });
  return filled.map((_, i) => {
    let sx = 0, sy = 0, n = 0;
    for (let j = Math.max(0, i - 12); j <= Math.min(filled.length - 1, i + 12); j++) {
      sx += filled[j][0]; sy += filled[j][1]; n++;
    }
    return [sx / n, sy / n];
  });
}

// ---------- chapters ----------
const list = $("chapter-list"), marks = $("timeline-marks");
CHAPTERS.forEach((c, i) => {
  const li = document.createElement("li");
  li.innerHTML = `<button><span class="meta"><span class="num">${String(i + 1).padStart(2, "0")}</span><span>${c.t.toFixed(1)}s</span></span><h3></h3><p></p></button>`;
  li.querySelector("h3").textContent = c.title;
  li.querySelector("p").textContent = c.line;
  li.querySelector("button").onclick = () => { seek(c.t + 0.01); play(); stage.scrollIntoView({ behavior: "smooth", block: "center" }); };
  list.append(li);
  const m = document.createElement("button");
  m.setAttribute("aria-label", `Chapter ${i + 1}: ${c.title}`);
  m.onclick = (e) => { e.stopPropagation(); seek(c.t + 0.01); };
  marks.append(m);
});
film.readyState ? placeMarks() : film.addEventListener("loadedmetadata", placeMarks);
function placeMarks() {
  [...marks.children].forEach((m, i) => (m.style.left = `${(100 * CHAPTERS[i].t) / film.duration}%`));
}

function chapterAt(t) {
  let i = 0;
  while (i + 1 < CHAPTERS.length && CHAPTERS[i + 1].t <= t) i++;
  return i;
}

function enterChapter(i) {
  const c = CHAPTERS[i];
  chapterIndex = i;
  $("third-no").textContent = String(i + 1).padStart(2, "0");
  $("third-title").textContent = c.title;
  $("third-line").textContent = c.line;
  const third = $("third");
  third.classList.remove("in");
  void third.offsetWidth; // restart the wipe-in animation
  third.classList.add("in");
  stage.classList.toggle("cine", !!c.cine && !reduced);
  stage.classList.toggle("off", !!c.off);
  if (c.off && !film.paused && !reduced) {
    $("flash").classList.remove("go");
    void $("flash").offsetWidth;
    $("flash").classList.add("go");
  }
  [...list.children].forEach((li, j) => li.classList.toggle("active", j === i));
  [...marks.children].forEach((m, j) => m.classList.toggle("past", j <= i));
}

// ---------- transport ----------
function play() {
  $("cover").classList.add("gone");
  film.play();
}
function seek(t) {
  film.currentTime = clamp(t, 0, film.duration || 24);
  snap = true;
}
function setSound(on) {
  film.muted = !on;
  $("sound").setAttribute("aria-pressed", on);
  $("sound").setAttribute("aria-label", on ? "Turn sound off" : "Turn sound on");
  $("sound").textContent = on ? "SOUND ON" : "SOUND OFF";
}

$("cover").onclick = () => {
  if (film.ended) seek(0);
  setSound(true); // the click is the user gesture browsers need for audio
  play();
};
$("sound").onclick = () => setSound(film.muted);
$("toggle").onclick = () => (film.paused ? play() : film.pause());
film.addEventListener("play", () => {
  $("toggle-icon").setAttribute("d", "M3 2h4v12H3zM9 2h4v12H9z");
  $("toggle").setAttribute("aria-label", "Pause");
});
film.addEventListener("pause", () => {
  $("toggle-icon").setAttribute("d", "M4 2l10 6-10 6z");
  $("toggle").setAttribute("aria-label", "Play");
});
film.addEventListener("ended", () => {
  $("cover-cta").textContent = "Replay";
  $("cover").classList.remove("gone");
});

const timeline = $("timeline");
const seekFromPointer = (e) => {
  const r = timeline.getBoundingClientRect();
  seek(((e.clientX - r.left) / r.width) * film.duration);
};
timeline.addEventListener("pointerdown", (e) => {
  timeline.setPointerCapture(e.pointerId);
  seekFromPointer(e);
});
timeline.addEventListener("pointermove", (e) => timeline.hasPointerCapture(e.pointerId) && seekFromPointer(e));
timeline.addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight") seek(film.currentTime + 1);
  if (e.key === "ArrowLeft") seek(film.currentTime - 1);
});
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && e.target === document.body) {
    e.preventDefault();
    film.paused ? play() : film.pause();
  }
});

// ---------- render loop ----------
function resize() {
  const r = hud.getBoundingClientRect(), dpr = devicePixelRatio || 1;
  hud.width = Math.round(r.width * dpr);
  hud.height = Math.round(r.height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
new ResizeObserver(resize).observe(hud);

function frame(now) {
  const dt = Math.min(0.1, (now - last) / 1000);
  last = now;
  const t = film.currentTime, dur = film.duration || 23.8;
  const i = chapterAt(t);
  if (i !== chapterIndex) enterChapter(i);
  const c = CHAPTERS[i];
  const slow = !reduced && c.slow && t < (c.until || Infinity) ? c.slow : 1;
  if (film.playbackRate !== slow) film.playbackRate = slow;
  stage.classList.toggle("slow", slow < 1);
  $("slowmo").textContent = `${slow}× SLOW`;
  const f = Math.min(Math.floor(t * FPS + 0.001), (overlay?.frames.length || 1) - 1);

  // virtual camera: ease toward the chapter's focus and zoom
  const target = c.focus === "key" && keyCenter.length ? keyCenter[f] : c.focus === "key" ? [960, 600] : c.focus;
  const z = reduced ? 1 : c.z;
  const a = snap ? 1 : 1 - Math.exp(-dt * 2.4), az = snap ? 1 : 1 - Math.exp(-dt * 1.7);
  view.x += (target[0] - view.x) * a;
  view.y += (target[1] - view.y) * a;
  view.z += (z - view.z) * az;
  snap = false;
  view.ox = clamp(0.5 - (view.x / W) * view.z, 1 - view.z, 0);
  view.oy = clamp(0.56 - (view.y / H) * view.z, 1 - view.z, 0);
  cam.style.transform = `translate(${view.ox * 100}%, ${view.oy * 100}%) scale(${view.z})`;

  $("timeline-fill").style.width = `${(100 * t) / dur}%`;
  timeline.setAttribute("aria-valuenow", t.toFixed(1));
  $("clock").textContent = `${t.toFixed(1).padStart(4, "0")} / ${dur.toFixed(1)}`;
  $("final").hidden = t < FINAL_AT;

  draw(f, t, c, now);
  requestAnimationFrame(frame);

// Deep link to a moment, e.g. index.html#t=13.9
const linked = parseFloat((location.hash.match(/t=([\d.]+)/) || [])[1]);
if (linked >= 0) {
  $("cover").classList.add("gone");
  film.readyState ? seek(linked) : film.addEventListener("loadedmetadata", () => seek(linked), { once: true });
}
}
requestAnimationFrame(frame);

// ---------- HUD ----------
const COLORS = { h: "#ff3b3b", d: "#3d8bff", volt: "#d4ff3f" };

function draw(f, t, c, now) {
  const cw = hud.clientWidth, ch = hud.clientHeight;
  ctx.clearRect(0, 0, cw, ch);
  if (!overlay || c.off || f >= CUT) return;
  const k = cw / W * view.z;
  const sx = (x) => (x / W * view.z + view.ox) * cw;
  const sy = (y) => (y / H * view.z + view.oy) * ch;

  const key = overlay.key[f];
  const players = overlay.frames[f] || [];
  const locked = !!key;
  if (locked && !wasLocked) lockedSince = now;
  wasLocked = locked;

  const lost = !locked && f < RELEASE && c.focus === "key";
  stage.classList.toggle("lost", lost);
  $("readout-state").textContent = lost ? "#00 LOST · REACQUIRING" : locked ? "LOCKED #00" : "TRACKING";
  $("readout-frame").textContent = `F ${String(f).padStart(3, "0")}`;
  $("readout-count").textContent = `${players.length + (locked ? 1 : 0)} TRACKED`;

  // everyone else: a team-coloured floor ring
  const dim = c.focus === "key" && locked ? 0.5 : 0.85;
  for (const [, x0, , x1, y1, team] of players) {
    const rx = Math.max(8, (x1 - x0) * 0.42 * k);
    ctx.globalAlpha = dim;
    ring(sx((x0 + x1) / 2), sy(y1), rx, rx * 0.3, COLORS[team], 2);
    ctx.globalAlpha = dim * 0.18;
    ctx.fillStyle = COLORS[team];
    ctx.fill();
  }
  ctx.globalAlpha = 1;

  if (locked) drawKey(f, key, sx, sy, k, now);
  if (f >= RELEASE) drawShot(t, sx, sy, k);
}

function ring(x, y, rx, ry, color, width) {
  ctx.beginPath();
  ctx.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}

function drawKey(f, [x0, y0, x1, y1], sx, sy, k, now) {
  const volt = COLORS.volt;
  const fx = sx((x0 + x1) / 2), fy = sy(y1);
  const rx = Math.max(16, (x1 - x0) * 0.6 * k), ry = rx * 0.3;

  // trail of recent floor positions
  ctx.lineCap = "round";
  for (let j = Math.max(1, f - 45); j <= f; j++) {
    const a = overlay.key[j - 1], b = overlay.key[j];
    if (!a || !b) continue;
    ctx.globalAlpha = ((j - (f - 45)) / 45) * 0.7;
    ctx.beginPath();
    ctx.moveTo(sx((a[0] + a[2]) / 2), sy(a[3]));
    ctx.lineTo(sx((b[0] + b[2]) / 2), sy(b[3]));
    ctx.strokeStyle = volt;
    ctx.lineWidth = 3;
    ctx.stroke();
  }
  ctx.globalAlpha = 1;

  // floor rings: filled core, solid ring, rotating dashed halo
  ctx.beginPath();
  ctx.ellipse(fx, fy, rx, ry, 0, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(212,255,63,.2)";
  ctx.fill();
  ring(fx, fy, rx, ry, volt, 2.5);
  ctx.setLineDash([9, 7]);
  ctx.lineDashOffset = reduced ? 0 : -now * 0.03;
  ring(fx, fy, rx * 1.4, ry * 1.4, volt, 1.5);
  ctx.setLineDash([]);

  // focus brackets that snap tight when the lock is acquired
  const lock = reduced ? 0 : Math.max(0, 1 - (now - lockedSince) / 450);
  const pad = 6 + 26 * lock * lock;
  const bx0 = sx(x0) - pad, by0 = sy(y0) - pad, bx1 = sx(x1) + pad, by1 = sy(y1) + pad;
  const len = Math.min(16, (bx1 - bx0) / 3);
  ctx.strokeStyle = volt;
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (const [x, y, dx, dy] of [[bx0, by0, 1, 1], [bx1, by0, -1, 1], [bx0, by1, 1, -1], [bx1, by1, -1, -1]]) {
    ctx.moveTo(x + dx * len, y);
    ctx.lineTo(x, y);
    ctx.lineTo(x, y + dy * len);
  }
  ctx.stroke();

  // name tag on a stem above the head
  const cw = hud.clientWidth;
  const hx = (bx0 + bx1) / 2, stemTop = Math.max(44, by0 - 30);
  ctx.beginPath();
  ctx.moveTo(hx, by0);
  ctx.lineTo(hx, stemTop);
  ctx.stroke();
  ctx.font = "800 22px 'Barlow Condensed', sans-serif";
  const numW = 40;
  ctx.font = "600 17px 'Barlow Condensed', sans-serif";
  const nameW = ctx.measureText("CHRISTIE").width + 50;
  const tx = clamp(hx - 12, 8, cw - numW - nameW - 8), ty = stemTop - 30;
  ctx.fillStyle = volt;
  ctx.fillRect(tx, ty, numW, 30);
  ctx.fillStyle = "rgba(10,11,13,.9)";
  ctx.fillRect(tx + numW, ty, nameW, 30);
  ctx.fillStyle = "#0a0b0d";
  ctx.font = "800 22px 'Barlow Condensed', sans-serif";
  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  ctx.fillText("00", tx + numW / 2, ty + 16);
  ctx.textAlign = "left";
  ctx.fillStyle = "#f1f0ea";
  ctx.font = "600 17px 'Barlow Condensed', sans-serif";
  ctx.fillText("CHRISTIE", tx + numW + 10, ty + 16);
  ctx.fillStyle = COLORS.d;
  ctx.font = "500 10px 'IBM Plex Mono', monospace";
  ctx.fillText("DAL", tx + numW + nameW - 32, ty + 16);
}

// Drawn (not tracked) shot arc from the release point to the rim, then a burst at the rim.
function drawShot(t, sx, sy, k) {
  const f = t * FPS;
  const r = overlay.key[RELEASE] || overlay.key[RELEASE - 1];
  if (!r) return;
  const p0 = [(r[0] + r[2]) / 2, r[1]], p2 = RIM, c1 = [(p0[0] + p2[0]) / 2, Math.min(p0[1], p2[1]) - 360];
  const u = clamp((f - RELEASE) / (SPLASH - RELEASE), 0, 1);
  const fade = clamp(1 - (f - SPLASH - 20) / 20, 0, 1);
  if (fade <= 0) return;
  const at = (s) => [
    (1 - s) ** 2 * p0[0] + 2 * (1 - s) * s * c1[0] + s * s * p2[0],
    (1 - s) ** 2 * p0[1] + 2 * (1 - s) * s * c1[1] + s * s * p2[1],
  ];
  ctx.globalAlpha = fade;
  ctx.strokeStyle = COLORS.volt;
  ctx.lineWidth = 3;
  ctx.setLineDash([2, 8]);
  ctx.lineCap = "round";
  ctx.beginPath();
  for (let s = 0; s <= u; s += 0.02) {
    const [x, y] = at(s);
    s === 0 ? ctx.moveTo(sx(x), sy(y)) : ctx.lineTo(sx(x), sy(y));
  }
  ctx.stroke();
  ctx.setLineDash([]);
  const [hx, hy] = at(u);
  ctx.fillStyle = COLORS.volt;
  ctx.beginPath();
  ctx.arc(sx(hx), sy(hy), 6, 0, Math.PI * 2);
  ctx.fill();
  const [ax, ay] = at(0.5);
  ctx.font = "500 10px 'IBM Plex Mono', monospace";
  ctx.textAlign = "center";
  ctx.fillText("SHOT ARC · DRAWN", sx(ax), sy(ay) - 14);
  ctx.textAlign = "left";

  if (f >= SPLASH) {
    const b = clamp((f - SPLASH) / 18, 0, 1);
    ctx.globalAlpha = (1 - b) * fade;
    for (const m of [1, 1.6]) ring(sx(RIM[0]), sy(RIM[1]), 70 * k * b * m + 6, 24 * k * b * m + 2, COLORS.volt, 3);
  }
  ctx.globalAlpha = 1;
}
