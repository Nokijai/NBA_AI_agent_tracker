// Vision pipeline: upload -> progress -> click court landmarks -> review the generated story.
// Uses shared window.postJson/window.uploadFile helpers from app.js.
(() => {
  const $ = (id) => document.getElementById(id);
  const STAGES = ["normalize", "segments", "track", "await_court_points", "court", "identify", "review_render",
    "events", "data_join", "metrics", "storyboard", "voice", "render", "publish"];
  const STAGE_LABEL = {
    normalize: "Normalize", segments: "Camera cuts", track: "Detect + track", await_court_points: "Court points (you)",
    court: "Court mapping", identify: "Identity", review_render: "Review video", events: "Events", data_join: "Data join",
    metrics: "Metrics", storyboard: "Storyboard agent", voice: "Voice", render: "Render", publish: "Publish",
  };

  // Court landmarks in feet, same names as services/worker/court.py.
  const LANDMARKS = (() => {
    const m = {};
    for (const [side, sx] of [["L", -1], ["R", 1]]) {
      m[`ft_center_${side}`] = [sx * 28, 0];
      m[`three_top_${side}`] = [sx * 18, 0];
      for (const [edge, sy] of [["far", -1], ["near", 1]]) {
        m[`corner_${side}_${edge}`] = [sx * 47, sy * 25];
        m[`lane_baseline_${side}_${edge}`] = [sx * 47, sy * 8];
        m[`lane_ft_${side}_${edge}`] = [sx * 28, sy * 8];
        m[`three_corner_baseline_${side}_${edge}`] = [sx * 47, sy * 22];
        m[`three_corner_end_${side}_${edge}`] = [sx * 33, sy * 22];
      }
    }
    for (const [edge, sy] of [["far", -1], ["near", 1]]) {
      m[`halfcourt_${edge}`] = [0, sy * 25];
      m[`center_circle_${edge}`] = [0, sy * 6];
    }
    return m;
  })();

  const state = { jobId: null, job: null, frame: null, anchors: {}, timer: null };
  const el = (tag, props = {}, text) => Object.assign(document.createElement(tag), props, text ? { textContent: text } : {});

  const roster = () => {
    const teams = [0, 1].map((i) => ({
      abbr: $(`team${i}-abbr`).value.trim().toUpperCase(),
      jersey: $(`team${i}-jersey`).value,
      players: $(`team${i}-numbers`).value.split(/[\s,]+/).filter(Boolean).map((number) => ({ number })),
    }));
    return teams.every((t) => t.abbr) ? { teams } : null;
  };

  const getJson = async (path) => {
    const response = await fetch(path, { cache: "no-store" });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
    return body;
  };

  const renderStages = (job) => {
    const list = $("pipe-stages");
    list.replaceChildren();
    const at = STAGES.indexOf(job.stage);
    STAGES.forEach((name, i) => {
      let cls = i < at ? "done" : i === at ? job.state : "todo";
      if (job.state === "completed") cls = "done";
      list.append(el("li", { className: cls }, STAGE_LABEL[name]));
    });
    $("pipe-message").textContent = job.error ? `Failed: ${job.error}` : job.message || `${STAGE_LABEL[job.stage] || job.stage}: ${job.state}`;
  };

  // ---------- court-point clicking ----------
  const drawPoints = () => {
    const canvas = $("pipe-canvas");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const pts = state.anchors[state.frame] || [];
    ctx.font = `${Math.round(canvas.width / 70)}px sans-serif`;
    for (const p of pts) {
      ctx.strokeStyle = "#ffe85a"; ctx.lineWidth = 3;
      ctx.beginPath(); ctx.arc(p.px[0], p.px[1], canvas.width / 160, 0, Math.PI * 2); ctx.stroke();
      ctx.fillStyle = "#ffe85a"; ctx.fillText(p.name, p.px[0] + 10, p.px[1] - 10);
    }
    const list = $("pipe-points");
    list.replaceChildren();
    Object.entries(state.anchors).forEach(([f, ps]) => ps.forEach((p, i) => {
      const remove = el("button", { className: "link", type: "button" }, "remove");
      remove.onclick = () => { ps.splice(i, 1); if (!ps.length) delete state.anchors[f]; drawPoints(); };
      const li = el("li", {}, `frame ${f} · ${p.name} @ ${p.px.map(Math.round).join(", ")} `);
      li.append(remove);
      list.append(li);
    }));
    const ready = Object.values(state.anchors).some((ps) => ps.length >= 4);
    $("pipe-submit").disabled = !ready;
    $("pipe-submit").textContent = ready ? "Submit court points and continue" : "Click at least 4 landmarks on one keyframe";
  };

  const showFrame = (kf) => {
    state.frame = kf.f;
    const img = $("pipe-frame");
    img.onload = () => {
      const canvas = $("pipe-canvas");
      canvas.width = img.naturalWidth; canvas.height = img.naturalHeight;  // canvas in native frame pixels
      drawPoints();
    };
    img.src = kf.url;
    document.querySelectorAll(".pipe-thumbs button").forEach((b) => b.classList.toggle("on", Number(b.dataset.f) === kf.f));
  };

  const showCourtTool = (job) => {
    if (!$("pipe-court").hidden) return;
    $("pipe-court").hidden = false;
    const select = $("pipe-landmark");
    select.replaceChildren(...Object.keys(LANDMARKS).map((n) => el("option", { value: n }, n.replaceAll("_", " "))));
    const thumbs = $("pipe-thumbs");
    thumbs.replaceChildren(...job.keyframes.map((kf) => {
      const b = el("button", { type: "button", className: "thumb" }, `frame ${kf.f}`);
      b.dataset.f = kf.f;
      b.onclick = () => showFrame(kf);
      return b;
    }));
    if (job.keyframes.length) showFrame(job.keyframes[Math.min(1, job.keyframes.length - 1)]);
  };

  $("pipe-canvas").addEventListener("click", (event) => {
    const canvas = event.currentTarget;
    const rect = canvas.getBoundingClientRect();
    const px = [(event.clientX - rect.left) * canvas.width / rect.width, (event.clientY - rect.top) * canvas.height / rect.height];
    const name = $("pipe-landmark").value;
    const pts = (state.anchors[state.frame] ||= []);
    const existing = pts.findIndex((p) => p.name === name);
    if (existing >= 0) pts.splice(existing, 1);  // re-clicking a landmark moves it
    pts.push({ name, px });
    drawPoints();
  });

  $("pipe-submit").addEventListener("click", async () => {
    $("pipe-submit").disabled = true;
    try {
      const anchors = Object.entries(state.anchors).filter(([, ps]) => ps.length >= 4)
        .map(([f, points]) => ({ f: Number(f), points }));
      const response = await fetch(`/api/jobs/${state.jobId}/court-points`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ anchors }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error);
      $("pipe-court").hidden = true;
      poll();
    } catch (error) {
      $("pipe-message").textContent = error.message;
      drawPoints();
    }
  });

  // ---------- results ----------
  const showResults = async (job, refresh = false) => {
    if (!$("pipe-results").hidden && !refresh) return;
    $("pipe-results").hidden = false;
    $("pipe-video").src = `${job.reviewVideoUrl}?t=${encodeURIComponent(job.updatedAt || "")}`;
    try {
      const [ident, hom] = await Promise.all([getJson(job.identitiesUrl), getJson(job.homographyUrl)]);
      const rows = Object.values(ident.tracks).filter((t) => t.role === "player" || t.role === "referee")
        .sort((a, b) => b.frames - a.frames).slice(0, 30);
      const table = $("pipe-identities");
      table.replaceChildren(el("tr", {}, ""));
      table.firstChild.append(...["Track ID", "Role", "Team", "#", "Matched name", "NBA player ID", "Confidence", "Frames"].map((h) => el("th", {}, h)));
      for (const t of rows) {
        const tr = el("tr");
        tr.append(...[t.track_id, t.role, t.team || "—", t.number || "?", t.name || "—", t.player_id || "—", t.confidence ?? "—", t.frames].map((v) => el("td", {}, String(v))));
        table.append(tr);
      }
      const drift = hom.validation.map((v) => `frame ${v.from_f}→${v.to_f}: ${v.mean_error_ft} ft`).join(" · ");
      $("pipe-court-quality").textContent =
        `Court fit at anchors: ${hom.anchors.map((a) => `${a.fit_error_ft} ft`).join(", ")}` + (drift ? ` · drift check ${drift}` : "");
    } catch (error) {
      $("pipe-court-quality").textContent = `Could not load result details: ${error.message}`;
    }
  };

  const fmt = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const showStory = async (job) => {
    if (!$("pipe-story").hidden) return;
    const analysis = await getJson(job.analysisUrl);
    $("pipe-story").hidden = false;
    const video = $("story-video");
    video.poster = job.posterUrl;
    video.src = `${job.finalVideoUrl}?t=${encodeURIComponent(job.updatedAt || "")}`;
    video.replaceChildren(el("track", { kind: "captions", srclang: "en", label: "AI commentary", src: job.captionsUrl }));  // subtitles are burned into final.mp4; this track is opt-in via CC
    $("story-download").href = job.finalVideoUrl;
    $("story-title").textContent = analysis.title || "Story";
    const list = $("story-beats");
    list.replaceChildren(...analysis.beats.map((b, i) => {
      const btn = el("button", { type: "button" }, `${fmt(b.start)} · ${b.headline || `Beat ${i + 1}`}`);
      btn.onclick = () => { video.currentTime = b.start + 0.01; video.play(); };
      return el("li", {}, "").appendChild(btn).parentNode;
    }));
    $("story-summary").replaceChildren(...(analysis.summary || []).map((line) => el("li", {}, line)));
    const show = () => {
      const t = video.currentTime;
      const i = analysis.beats.findIndex((b) => b.start <= t && t < b.end);
      list.querySelectorAll("button").forEach((b, k) => b.classList.toggle("on", k === i));
      const b = analysis.beats[i];
      $("beat-time").textContent = b ? `BEAT ${i + 1} · ${fmt(b.start)}–${fmt(b.end)}` : "END";
      $("beat-headline").textContent = b ? b.headline : analysis.title;
      $("beat-commentary").textContent = b ? b.commentary : (analysis.summary || []).join(" ");
      $("beat-stat").textContent = b && b.stat ? `${b.stat.value} · ${b.stat.label}${b.stat.source === "official" ? " (official)" : ""}` : "";
    };
    video.addEventListener("timeupdate", show);
    show();
  };

  const poll = async () => {
    clearTimeout(state.timer);
    try {
      const job = await getJson(`/api/jobs/${state.jobId}`);
      state.job = job;
      renderStages(job);
      if (job.state === "waiting" && job.stage === "await_court_points") showCourtTool(job);
      if (job.reviewVideoUrl) showResults(job, job.state === "completed");
      if (job.state === "completed") return showStory(job);
      if (job.state === "failed") return;
    } catch (error) {
      $("pipe-message").textContent = error.message;
    }
    state.timer = setTimeout(poll, 4000);
  };

  const open = (jobId) => {
    state.jobId = jobId;
    history.replaceState(null, "", `#job=${jobId}`);
    $("pipe-status").hidden = false;
    $("pipe-job").textContent = jobId;
    poll();
  };

  $("pipe-video-input").addEventListener("change", () => {
    const file = $("pipe-video-input").files[0];
    $("pipe-video-label").textContent = file?.name ?? "Choose an MP4 file";
    $("pipe-run").disabled = !file;
  });

  $("pipe-data-input").addEventListener("change", () => {
    $("pipe-data-label").textContent = $("pipe-data-input").files[0]?.name ?? "Choose possession_data.json";
  });

  $("pipe-run").addEventListener("click", async () => {
    $("pipe-run").disabled = true;
    try {
      const jobId = crypto.randomUUID();
      $("pipe-message").textContent = "Uploading video…";
      $("pipe-status").hidden = false;
      const videoKey = await window.uploadFile(jobId, "video", $("pipe-video-input").files[0]);
      const dataFile = $("pipe-data-input").files[0];
      const dataKey = dataFile ? await window.uploadFile(jobId, "data", dataFile) : undefined;
      await window.postJson("/api/jobs", { jobId, videoKey, dataKey, roster: roster(), drawTeam: $("pipe-draw").value || undefined });
      open(jobId);
    } catch (error) {
      $("pipe-message").textContent = error.message;
      $("pipe-run").disabled = false;
    }
  });

  const fromHash = location.hash.match(/job=([0-9a-f-]{36})/i);
  if (fromHash) open(fromHash[1]);
})();
