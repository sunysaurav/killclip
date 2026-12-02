// Trim, Short and Montage, on the new frame. Their redesigns come later (Trim with Battlefield,
// Short with GTA, Montage with Marvel Rivals); here they only stop sharing element ids and stop
// writing into screens they no longer own. Every lookup goes through ctx.q, scoped to this screen.
import { errText, esc, fmt, gradeOptions, state, toast, waitForJob } from "./core.js";

// ---- Trim: one moment, a filmstrip, two handles ---------------------------------------------
export async function screenTrim(ctx, pid, mid) {
  const s = await ctx.api.get(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(mid)}/strip`);
  if (!ctx.alive()) return;
  const q = ctx.q;
  const m = s.moment;
  const span = s.t1 - s.t0;
  let tIn = m.clip_start, tOut = m.clip_end;

  ctx.root.innerHTML = `
    <nav class="crumbs" aria-label="Breadcrumb"><a href="#/">Library</a><span>/</span>
      <a href="#/p/${encodeURIComponent(pid)}">${esc(pid)}</a><span>/</span><span style="color:var(--ink)">Trim: moment ${esc(m.id)}</span></nav>
    <header class="head"><h1>Trim</h1>
      <span class="dim">${esc(m.labels?.join(", ") || `${m.kills} kill${m.kills === 1 ? "" : "s"}`)}</span>
      <div class="grow"></div>
      <a class="btn quiet" href="#/p/${encodeURIComponent(pid)}">Back to moments</a></header>
    <div class="trim">
      <div>
        <div class="peek" id="peek"></div>
        <div class="readout"><span>in <b id="r-in"></b></span><span>out <b id="r-out"></b></span>
          <span>length <b id="r-len"></b></span><span>at <b id="r-at">–</b></span></div>
        <label>Colour <select id="grade">${gradeOptions()}</select></label>
        <div class="row"><button class="primary" id="cut">Cut this clip</button>
          <button id="save">Save in/out</button><span class="hint" id="msg"></span></div>
      </div>
      <div><p class="hint">Drag the pink handles. Cyan marks are the kills the detector found.
        Hover anywhere to see that frame. (Trimming anywhere in the recording comes in Step 1.)</p>
        <div id="result"></div></div>
    </div>
    <div class="stripwrap"><div class="strip" id="strip">
      <img src="${esc(s.url)}" id="stripimg" alt="">
      <div class="shade" id="shade-l"></div><div class="shade" id="shade-r"></div>
      ${(m.kill_times || []).map((t) => `<div class="tick" style="left:${((t - s.t0) / span) * 100}%"></div>`).join("")}
      <div class="handle" id="h-in"></div><div class="handle" id="h-out"></div>
      <div class="cursor" id="cur"></div>
    </div></div>`;

  const strip = q("#strip"), img = q("#stripimg"), peek = q("#peek");
  img.onload = () => {
    if (!ctx.alive()) return;
    strip.style.width = img.naturalWidth + "px";
    peek.style.backgroundImage = `url(${s.url})`;
    peek.style.backgroundSize = `${s.frames * 480}px 270px`;
    showAt(m.kill_times?.[0] ?? m.start);
    layout();
    q("#h-in").scrollIntoView({ inline: "center", block: "nearest" });
  };

  const tAt = (x) => s.t0 + Math.max(0, Math.min(1, x / strip.clientWidth)) * span;
  const xAt = (t) => ((t - s.t0) / span) * 100;
  function showAt(t) {
    const i = Math.max(0, Math.min(s.frames - 1, Math.floor(((t - s.t0) / span) * s.frames)));
    peek.style.backgroundPosition = `-${i * 480}px 0`;
    q("#r-at").textContent = t.toFixed(1) + "s";
    q("#cur").style.left = xAt(t) + "%";
  }
  function layout() {
    q("#h-in").style.left = xAt(tIn) + "%";
    q("#h-out").style.left = xAt(tOut) + "%";
    q("#shade-l").style.cssText = `left:0;width:${xAt(tIn)}%`;
    q("#shade-r").style.cssText = `left:${xAt(tOut)}%;right:0`;
    q("#r-in").textContent = fmt.tenth(tIn);
    q("#r-out").textContent = fmt.tenth(tOut);
    q("#r-len").textContent = (tOut - tIn).toFixed(1) + "s";
  }

  let drag = null;
  strip.addEventListener("pointerdown", (e) => {
    if (e.target.id === "h-in") drag = "in";
    else if (e.target.id === "h-out") drag = "out";
    else return;
    strip.setPointerCapture(e.pointerId);
  });
  strip.addEventListener("pointermove", (e) => {
    const x = e.clientX - strip.getBoundingClientRect().left;
    const t = Math.round(tAt(x) * 10) / 10;
    showAt(t);
    if (drag === "in") tIn = Math.min(t, tOut - 0.5);
    if (drag === "out") tOut = Math.max(t, tIn + 0.5);
    if (drag) layout();
  });
  strip.addEventListener("pointerup", () => { drag = null; });

  const save = () => ctx.api.put(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(mid)}`, { clip_start: tIn, clip_end: tOut });
  q("#save").onclick = async () => { await save(); q("#msg").textContent = "saved"; };
  q("#cut").onclick = async () => {
    try {
      await save();
      q("#cut").disabled = true;
      q("#msg").textContent = "cutting… (it keeps going if you leave this screen)";
      const job = await ctx.api.post("/api/jobs", { kind: "cut", project: pid,
        args: { moments: [{ ...m, clip_start: tIn, clip_end: tOut }], grade: q("#grade").value } });
      const done = await waitForJob(job.id, ctx.signal);
      if (!ctx.alive()) return;
      q("#cut").disabled = false;
      if (done.state !== "done") { q("#msg").textContent = done.error || done.state; return; }
      const path = done.result.clips[0];
      q("#msg").textContent = "done";
      q("#result").innerHTML = `<video class="result" controls src="/media/file?path=${encodeURIComponent(path)}"></video>
        <p class="hint mono">${esc(path)}</p>
        <a class="btn sm" href="#/short?clip=${encodeURIComponent(path)}">Make a Short from this</a>`;
    } catch (e) {
      if (e.name === "AbortError" || !ctx.alive()) return;
      q("#cut").disabled = false;
      q("#msg").textContent = errText(e);
    }
  };
}

// ---- Short: title, captions, a phone-shaped preview (replaced by Build in Resolve in Step 2) ----
export async function screenShort(ctx, clipFromUrl) {
  const clips = await ctx.api.get("/api/clips");
  if (!ctx.alive()) return;
  const q = ctx.q;
  if (!clips.length) {
    ctx.root.innerHTML = `<div class="empty"><b>No clips yet</b><div>Cut a clip first: open a recording, pick a moment, and cut it.</div>
      <a class="btn primary" href="#/">Library</a></div>`;
    return;
  }
  const S = state.server.short;
  let cues = [];
  ctx.root.innerHTML = `
    <header class="head"><div class="titles"><h1>Short</h1>
      <div class="dim">The current composer. Step 2 replaces it with Build in Resolve.</div></div></header>
    <div class="composer">
      <div class="pane">
        <h2>Short</h2>
        <label>Clip <select id="clip">${clips.map((c) =>
          `<option value="${esc(c.path)}">${esc(c.project)} · ${esc(c.name)}</option>`).join("")}</select></label>
        <label>Title <input id="title" placeholder="He said he could drive"></label>
        <label>Platform <select id="platform">${Object.keys(S.safe).map((p) =>
          `<option${p === "reels" ? " selected" : ""}>${esc(p)}</option>`).join("")}</select></label>
        <label>Gameplay crop: <b id="aspect-v"></b>
          <input type="range" id="aspect" min="1.0" max="1.78" step="0.01" value="1.33"></label>
        <label>Background dim: <b id="dim-v"></b>
          <input type="range" id="dim" min="0" max="0.6" step="0.05" value="0.2"></label>
        <div class="row"><button id="read">Read the game's captions</button><span class="hint" id="cmsg"></span></div>
        <table class="cues" id="cues"></table>
        <div class="row"><button class="link" id="addcue">+ caption line</button></div>
        <div class="row"><button class="primary" id="render">Render Short</button><span class="hint" id="msg"></span></div>
      </div>
      <div><canvas class="phone" id="phone" width="270" height="480"></canvas>
        <p class="hint">Shaded bands are where the platform draws its own buttons and text.</p></div>
      <div id="result"></div>
    </div>`;
  if (clipFromUrl) q("#clip").value = clipFromUrl;

  const still = new Image();
  const loadStill = () => { still.src = `/api/still?path=${encodeURIComponent(q("#clip").value)}&t=3`; };
  still.onload = () => { if (ctx.alive()) draw(); };
  loadStill();

  function draw() {
    const c = q("#phone"), g = c.getContext("2d");
    const k = c.width / S.w;
    const aspect = parseFloat(q("#aspect").value);
    const dim = parseFloat(q("#dim").value);
    q("#aspect-v").textContent = aspect >= 1.77 ? "full 16:9" : aspect.toFixed(2);
    q("#dim-v").textContent = dim.toFixed(2);
    const [top, bottom] = S.safe[q("#platform").value];
    const panelH = Math.round(S.w / aspect / 2) * 2, panelY = (S.h - panelH) / 2;
    g.fillStyle = "#000"; g.fillRect(0, 0, c.width, c.height);
    if (still.naturalWidth) {
      g.save(); g.filter = `blur(6px) brightness(${1 - dim})`;
      const sc = Math.max(c.width / still.naturalWidth, c.height / still.naturalHeight);
      g.drawImage(still, (c.width - still.naturalWidth * sc) / 2, (c.height - still.naturalHeight * sc) / 2,
        still.naturalWidth * sc, still.naturalHeight * sc);
      g.restore();
      const srcAspect = still.naturalWidth / still.naturalHeight;
      const sw = aspect < srcAspect ? still.naturalHeight * aspect : still.naturalWidth;
      g.drawImage(still, (still.naturalWidth - sw) / 2, 0, sw, still.naturalHeight, 0, panelY * k, c.width, panelH * k);
    }
    const title = q("#title").value.toUpperCase();
    if (title) text(g, title, (top + (panelY - top) / 2) * k, 96 * k, "Anton, Impact, sans-serif", c.width * 0.86);
    const cap = cues[0]?.[2];
    if (cap) text(g, cap, (panelY + panelH + (S.h - bottom - (panelY + panelH)) / 2) * k, 64 * k, "bold 1em Arial, sans-serif", c.width * 0.84);
    g.fillStyle = "rgba(255,46,136,.18)";
    g.fillRect(0, 0, c.width, top * k);
    g.fillRect(0, c.height - bottom * k, c.width, bottom * k);
  }
  function text(g, str, cy, size, family, maxW) {
    g.font = `${family.startsWith("bold") ? "bold " : ""}${size}px ${family.replace(/^bold 1em /, "")}`;
    const words = str.split(" "), lines = []; let cur = "";
    for (const w of words) {
      const t = (cur + " " + w).trim();
      if (g.measureText(t).width <= maxW || !cur) cur = t; else { lines.push(cur); cur = w; }
    }
    if (cur) lines.push(cur);
    const lh = size * 1.18; let y = cy - (lh * lines.length) / 2 + size * 0.85;
    g.textAlign = "center"; g.lineJoin = "round";
    for (const l of lines) {
      g.lineWidth = Math.max(2, size / 6); g.strokeStyle = "#000"; g.strokeText(l, 270 / 2, y);
      g.fillStyle = "#fff"; g.fillText(l, 270 / 2, y); y += lh;
    }
  }
  function renderCues() {
    q("#cues").innerHTML = cues.map((c, i) => `<tr>
      <td><input class="num" data-i="${i}" data-k="0" value="${c[0].toFixed(1)}" aria-label="Start"></td>
      <td><input class="num" data-i="${i}" data-k="1" value="${c[1].toFixed(1)}" aria-label="End"></td>
      <td><input data-i="${i}" data-k="2" value="${esc(c[2])}" aria-label="Line"></td>
      <td><button class="link" data-del="${i}" aria-label="Remove line">×</button></td></tr>`).join("");
  }

  for (const id of ["title", "platform", "aspect", "dim"]) q("#" + id).addEventListener("input", draw);
  q("#clip").addEventListener("change", () => { cues = []; renderCues(); loadStill(); });
  q("#cues").addEventListener("input", (e) => {
    const { i, k } = e.target.dataset;
    cues[i][k] = k === "2" ? e.target.value : parseFloat(e.target.value) || 0;
    if (i === "0") draw();
  });
  q("#cues").addEventListener("click", (e) => {
    if (e.target.dataset.del !== undefined) { cues.splice(+e.target.dataset.del, 1); renderCues(); draw(); }
  });
  q("#addcue").onclick = () => { const last = cues.at(-1)?.[1] ?? 0; cues.push([last, last + 2, ""]); renderCues(); };
  q("#read").onclick = async () => {
    const clip = clips.find((c) => c.path === q("#clip").value);
    q("#cmsg").textContent = "reading…";
    try {
      const job = await ctx.api.post("/api/jobs", { kind: "captions", project: clip.project, args: { clip: clip.path } });
      const done = await waitForJob(job.id, ctx.signal);
      if (!ctx.alive()) return;
      if (done.state !== "done") { q("#cmsg").textContent = done.error || done.state; return; }
      cues = done.result.cues;
      q("#cmsg").textContent = `${cues.length} lines`;
      renderCues(); draw();
    } catch (e) { if (ctx.alive() && e.name !== "AbortError") q("#cmsg").textContent = errText(e); }
  };
  q("#render").onclick = async () => {
    const clip = clips.find((c) => c.path === q("#clip").value);
    const aspect = parseFloat(q("#aspect").value);
    q("#render").disabled = true; q("#msg").textContent = "rendering… (it keeps going if you leave)";
    try {
      const name = clip.name.replace(/\.mp4$/, "") + `-${Date.now() % 100000}.mp4`;
      const out = clip.path.replace(/[^/]+$/, `shorts/${name}`);
      const job = await ctx.api.post("/api/jobs", { kind: "short", project: clip.project, args: {
        clip: clip.path, title: q("#title").value, cues, platform: q("#platform").value,
        dim: parseFloat(q("#dim").value), panel_aspect: aspect >= 1.77 ? null : aspect, out } });
      const done = await waitForJob(job.id, ctx.signal);
      if (!ctx.alive()) return;
      q("#render").disabled = false;
      if (done.state !== "done") { q("#msg").textContent = done.error || done.state; return; }
      q("#msg").textContent = "done";
      q("#result").innerHTML = `<video class="result" style="max-width:360px" controls
        src="/media/file?path=${encodeURIComponent(done.result.short)}"></video><p class="hint mono">${esc(done.result.short)}</p>`;
    } catch (e) {
      if (!ctx.alive() || e.name === "AbortError") return;
      q("#render").disabled = false; q("#msg").textContent = errText(e);
    }
  };
  draw();
}

// ---- Montage: kept kills from several projects, on the beat ---------------------------------
export async function screenMontage(ctx) {
  const projects = state.server.projects.filter((p) => p.has_events);
  const q = ctx.q;
  if (!projects.length) {
    ctx.root.innerHTML = `<div class="empty"><b>Nothing to montage yet</b><div>Detect at least one recording first.</div>
      <a class="btn primary" href="#/">Library</a></div>`;
    return;
  }
  ctx.root.innerHTML = `
    <header class="head"><div class="titles"><h1>Montage</h1>
      <div class="dim">Kept kills from the recordings you tick, cut on the beat.</div></div></header>
    <div class="mgrid">
      <div class="pane">
        <h2>Montage</h2>
        <div class="checks">${projects.map((p) =>
          `<label><input type="checkbox" value="${esc(p.id)}" checked> ${esc(p.name)} <span class="hint">${p.moments}</span></label>`).join("")}</div>
        <label>Music file <input id="music" placeholder="/path/to/track.mp3"></label>
        <div id="music-pick" class="hint"></div>
        <label>Style <select id="style">${state.server.styles.map((s) => `<option>${esc(s)}</option>`).join("")}</select></label>
        <label>Beats per kill <input id="bpk" type="number" min="1" max="8" value="4"></label>
        <label>Start this far into the track (seconds) <input id="mstart" type="number" min="0" step="1" placeholder="0"></label>
        <label>Streak gap (seconds) <input id="gap" type="number" min="0" step="1" value="6"></label>
        <label>Colour <select id="grade">${gradeOptions()}</select></label>
        <div class="row"><button id="plan">Plan</button>
          <button class="primary" id="render" disabled>Render</button><span class="hint" id="msg"></span></div>
      </div>
      <div id="out"><p class="hint">Plan first: it reads the track and shows which kill lands on which beat
        in a few seconds, before anything is encoded.</p></div>
    </div>`;

  const findAudio = async (dir, depth = 0) => {
    const b = await ctx.api.get(dir ? `/api/browse?path=${encodeURIComponent(dir)}` : "/api/browse");
    const hits = b.entries.filter((e) => e.kind === "audio");
    if (depth < 2) for (const d of b.entries.filter((e) => e.kind === "dir").slice(0, 8)) hits.push(...await findAudio(d.path, depth + 1));
    return hits;
  };
  findAudio(null).then((hits) => {
    if (!ctx.alive() || !hits.length) return;
    q("#music-pick").innerHTML = "Found: " + hits.slice(0, 6).map((h) =>
      `<button class="chip" data-music="${esc(h.path)}">${esc(h.name)}</button>`).join(" ");
    q("#music").value ||= hits[0].path;
  }).catch(() => {});
  q("#music-pick").addEventListener("click", (e) => { if (e.target.dataset.music) q("#music").value = e.target.dataset.music; });

  const body = () => ({
    projects: ctx.qa(".checks input:checked").map((i) => i.value),
    music: q("#music").value.trim(), style: q("#style").value,
    beats_per_kill: parseInt(q("#bpk").value, 10) || 4,
    music_start: q("#mstart").value === "" ? null : parseFloat(q("#mstart").value),
    streak_gap: parseFloat(q("#gap").value) || 0,
  });
  q("#plan").onclick = async () => {
    q("#msg").textContent = "reading the track…";
    try {
      const p = await ctx.api.post("/api/plan", body());
      if (!ctx.alive()) return;
      q("#msg").textContent = "";
      q("#render").disabled = false;
      q("#out").innerHTML = `
        <div class="stat"><div><b>${p.tempo}</b><span>BPM</span></div>
          <div><b>${p.used}/${p.kills}</b><span>kills fit</span></div>
          <div><b>${p.slots.length}</b><span>slots</span></div>
          <div><b>${p.length}s</b><span>long</span></div></div>
        ${p.unused ? `<p class="hint">${p.unused} kills did not fit the track. Fewer beats per kill, or a later start, fits more.</p>` : ""}
        <table class="slots"><tr><th>#</th><th>on the track</th><th>kills at</th><th>recording</th></tr>
        ${p.slots.map((s, i) => `<tr><td>${i + 1}</td><td>${fmt.time(s.start)}–${fmt.time(s.end)}</td>
          <td>${s.kills.map((k) => k.toFixed(1) + "s").join(", ")}</td><td>${esc(s.video)}</td></tr>`).join("")}</table>`;
    } catch (e) { if (ctx.alive() && e.name !== "AbortError") q("#msg").textContent = errText(e); }
  };
  q("#render").onclick = async () => {
    const b = body();
    q("#render").disabled = true; q("#msg").textContent = "rendering… (it keeps going if you leave)";
    try {
      const job = await ctx.api.post("/api/jobs", { kind: "beatsync", project: null, args: {
        projects: b.projects, music: b.music, style: b.style, beats_per_kill: b.beats_per_kill,
        music_start: b.music_start, streak_gap: b.streak_gap, grade: q("#grade").value } });
      const done = await waitForJob(job.id, ctx.signal);
      if (!ctx.alive()) return;
      q("#render").disabled = false;
      if (done.state !== "done") { q("#msg").textContent = done.error || done.state; return; }
      q("#msg").textContent = `${done.result.kills} kills, ${done.result.slots} slots`;
      q("#out").insertAdjacentHTML("afterbegin", `<video class="result" controls
        src="/media/file?path=${encodeURIComponent(done.result.montage)}"></video><p class="hint mono">${esc(done.result.montage)}</p>`);
    } catch (e) {
      if (!ctx.alive() || e.name === "AbortError") return;
      q("#render").disabled = false; q("#msg").textContent = errText(e);
      toast({ title: "Montage did not start", detail: errText(e), kind: "failed" });
    }
  };
}
