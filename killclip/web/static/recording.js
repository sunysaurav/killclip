// Recording: one recording's moments. Keep or drop, trim, cut the kept ones.
// The whole-recording timeline and the preview player come with Step 1.
import { errText, esc, fmt, gamePill, gradeOptions, state, toast } from "./core.js";

export async function screenRecording(ctx, pid) {
  let d = await ctx.api.get(`/api/projects/${encodeURIComponent(pid)}`);
  if (!ctx.alive()) return;
  const p = d.project, info = p.info || {};

  ctx.root.innerHTML = `
    <nav class="crumbs" aria-label="Breadcrumb"><a href="#/">Library</a><span>/</span><span style="color:var(--ink)">${esc(p.name)}</span></nav>
    <header class="head">
      <div class="titles">
        <h1 class="ell">${esc(p.name)}</h1>
        <div class="toolbar small dim">${gamePill(p.game)}
          ${p.player ? `<span>Player <b style="color:var(--ink)">${esc(p.player)}</b></span>` : ""}
          <span class="mono">${fmt.time(info.duration)} · ${info.width || "?"}x${info.height || "?"} ${info.fps ? info.fps.toFixed(2) + " fps" : ""} ${info.hdr ? "HDR" : "SDR"}</span>
          <span id="count"></span></div>
      </div>
      <div class="grow"></div>
      <button type="button" id="redetect">Re-detect</button>
      <label class="sr" for="grade">Colour for the cut</label>
      <select id="grade" title="Colour for the cut">${gradeOptions()}</select>
      <button type="button" class="primary" id="cut">Cut kept clips</button>
    </header>
    <div id="banner"></div>
    <div class="toolbar"><div class="th">Moments</div><div class="grow"></div>
      <button type="button" class="sm" id="keepall">Keep all</button><button type="button" class="sm" id="dropall">Drop all</button></div>
    <section id="moments" aria-label="Moments"></section>`;

  const detectJob = () => [...state.jobs.values()].find((j) => j.project === pid && j.kind === "detect"
    && (j.state === "running" || j.state === "queued"));
  const clipFor = (m) => (d.artifacts?.clips || []).find((c) => c.name.startsWith(`kill_${String(m.id).padStart(2, "0")}_`) && c.name.endsWith(".mp4"));

  function render() {
    if (!ctx.alive()) return;
    const ms = d.moments, kept = ms.filter((m) => m.keep).length;
    ctx.q("#count").textContent = ms.length ? `${ms.length} moments · ${kept} kept` : "";
    ctx.q("#cut").textContent = `Cut ${kept} kept clip${kept === 1 ? "" : "s"}`;
    ctx.q("#cut").disabled = !kept;
    const job = detectJob();
    const pct = job && fmt.pct(job.progress);
    ctx.q("#banner").innerHTML = job ? `<div class="banner"><span class="dot running"></span>
        <div class="grow">Detecting · ${esc(job.progress?.stage || job.state)}${pct != null ? ` · ${pct}%` : ""}. The moments below update when it finishes.</div>
        <a class="btn sm quiet" href="#/jobs?id=${encodeURIComponent(job.id)}">View job</a></div>`
      : !d.video_exists ? `<div class="banner warn"><span class="dot" style="background:var(--warn)"></span>
        <div class="grow">This recording is not at its saved path (<span class="mono">${esc(p.video)}</span>). Moments and trims still open; cutting waits until it is back.</div></div>` : "";
    ctx.q("#moments").innerHTML = ms.length ? `<div class="grid">${ms.map(card).join("")}</div>`
      : `<div class="empty"><b>No moments yet</b><div>${job ? "Detect is running." : "Run Detect to find them."}</div></div>`;
  }

  function card(m) {
    const label = m.labels?.length ? m.labels.join(", ")
      : `${m.kills} kill${m.kills === 1 ? "" : "s"}${m.victims?.length ? " · " + m.victims.join(", ") : ""}`;
    const clip = clipFor(m);
    const trim = `#/p/${encodeURIComponent(pid)}/m/${encodeURIComponent(m.id)}`;
    return `<article class="moment${m.keep ? "" : " dropped"}">
      <a href="${trim}" aria-label="Trim moment ${m.id}"><img loading="lazy" alt=""
        src="/media/thumb/${encodeURIComponent(pid)}/m${String(m.id).padStart(2, "0")}.jpg" onerror="this.style.visibility='hidden'"></a>
      <div class="meta">
        <div class="toolbar" style="gap:8px"><b class="mono">${fmt.time(m.start)}</b><span class="pill">${esc(label)}</span></div>
        <div class="small dim mono">clip ${fmt.tenth(m.clip_start)} to ${fmt.tenth(m.clip_end)} · ${(m.clip_end - m.clip_start).toFixed(1)} s</div>
        ${clip ? `<div class="small ell" style="color:var(--good)">Cut · <a class="mono" href="#/exports?path=${encodeURIComponent(clip.path)}">${esc(clip.name)}</a></div>` : ""}
        <div class="acts">
          <button type="button" class="sm" data-keep="${esc(m.id)}" aria-pressed="${m.keep}">${m.keep ? "Drop" : "Keep"}</button>
          <a class="btn sm" href="${trim}">Trim</a></div>
      </div></article>`;
  }

  async function reload() {
    d = await ctx.api.get(`/api/projects/${encodeURIComponent(pid)}`);
    render();
  }

  async function setKeep(ids, keep) {
    for (const id of ids) await ctx.api.put(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(id)}`, { keep });
    for (const m of d.moments) if (ids.includes(m.id)) m.keep = keep;
    render();
  }

  ctx.root.addEventListener("click", (e) => {
    const t = e.target.closest("[data-keep]");
    if (!t) return;
    const m = d.moments.find((x) => String(x.id) === t.dataset.keep);
    setKeep([m.id], !m.keep).catch((err) => toast({ title: "Could not save", detail: errText(err), kind: "failed" }));
  });
  ctx.q("#keepall").onclick = () => setKeep(d.moments.map((m) => m.id), true);
  ctx.q("#dropall").onclick = () => setKeep(d.moments.map((m) => m.id), false);
  ctx.q("#redetect").onclick = async () => {
    await ctx.api.post("/api/jobs", { kind: "detect", project: pid, args: {} });
    toast({ title: "Detect started", detail: p.name, actions: [{ label: "Jobs", href: "#/jobs" }] });
    render();
  };
  ctx.q("#cut").onclick = async () => {
    const keep = d.moments.filter((m) => m.keep);
    if (!keep.length) return;
    await ctx.api.post("/api/jobs", { kind: "cut", project: pid,
      args: { moments: keep, grade: ctx.q("#grade").value, edl: true, fcpxml: true } });
    toast({ title: `Cutting ${keep.length} clip${keep.length === 1 ? "" : "s"}`, detail: p.name, actions: [{ label: "Jobs", href: "#/jobs" }] });
  };
  ctx.on("job", (j) => { if (j.project === pid) render(); });
  ctx.on("progress", (j) => { if (j.project === pid) render(); });
  ctx.on("project", (e) => { if (e.id === pid) reload().catch(() => {}); });
  render();
}
