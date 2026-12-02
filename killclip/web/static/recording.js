// Recording: one recording's moments. Keep or drop, trim, cut the kept ones.
// The whole-recording timeline and the preview player come with Step 1.
import { errText, esc, fmt, gamePill, state, toast } from "./core.js";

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
      <button type="button" class="primary" id="cut">Cut kept clips</button>
    </header>
    <div id="banner"></div>
    <div class="toolbar"><div class="th">Moments</div>
      <span class="small dim">Tick two or more to merge a mission into one clip.</span><div class="grow"></div>
      <button type="button" class="sm" id="keepall">Keep all</button><button type="button" class="sm" id="dropall">Drop all</button></div>
    <div class="banner mergebar" id="mergebar" hidden></div>
    <section id="moments" aria-label="Moments"></section>`;
  const selected = new Set();

  const detectJob = () => [...state.jobs.values()].find((j) => j.project === pid && j.kind === "detect"
    && (j.state === "running" || j.state === "queued"));
  // the exact name the worker writes, so an old cut of a merge's first member is not shown as the merge's
  const clipName = (m) => `kill_${String(m.id).padStart(2, "0")}_${String(Math.floor(m.start)).padStart(5, "0")}s_x${m.kills ?? 1}.mp4`;
  const clipFor = (m) => (d.artifacts?.clips || []).find((c) => c.name === clipName(m));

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
    for (const id of [...selected]) if (!ms.some((m) => String(m.id) === id)) selected.delete(id);
    ctx.q("#moments").innerHTML = ms.length ? `<div class="grid">${ms.map(card).join("")}</div>`
      : `<div class="empty"><b>No moments yet</b><div>${job ? "Detect is running." : "Run Detect to find them."}</div></div>`;
    renderMergeBar();
  }

  const len = (a, b) => { const s = b - a; return s >= 60 ? fmt.time(s) : `${s.toFixed(1)} s`; };

  // What a merge of the ticked moments would make: one clip from the first to the last, with every
  // moment in between (the server applies the same rule).
  function mergePlan() {
    const picked = d.moments.filter((m) => selected.has(String(m.id)));
    if (!picked.length) return null;
    const lo = Math.min(...picked.map((m) => m.clip_start)), hi = Math.max(...picked.map((m) => m.clip_end));
    const inside = d.moments.filter((m) => m.clip_end > lo && m.clip_start < hi);
    return { picked, lo, hi, inside, kills: inside.reduce((n, m) => n + (m.kills || 0), 0) };
  }

  function renderMergeBar() {
    const bar = ctx.q("#mergebar"), p = mergePlan();
    bar.hidden = !p;
    if (!p) return;
    const extra = p.inside.length - p.picked.length;
    bar.innerHTML = `<span class="dot running"></span>
      <div class="grow" style="min-width:0">${p.picked.length} ticked${p.inside.length >= 2
        ? ` · one clip from <b class="mono">${fmt.tenth(p.lo)}</b> to <b class="mono">${fmt.tenth(p.hi)}</b> (${len(p.lo, p.hi)}),
           ${p.inside.length} moments${extra > 0 ? ` (${extra} in between)` : ""}, ${p.kills} kill${p.kills === 1 ? "" : "s"}`
        : " · tick one more, or one further along, to merge"}</div>
      <button type="button" class="sm quiet" id="m-clear">Clear</button>
      <button type="button" class="sm primary" id="m-go"${p.inside.length >= 2 ? "" : " disabled"}>Merge into one clip</button>`;
    bar.querySelector("#m-clear").onclick = () => { selected.clear(); render(); };
    bar.querySelector("#m-go").onclick = doMerge;
  }

  async function doMerge() {
    const p = mergePlan();
    if (!p || p.inside.length < 2) return;
    ctx.q("#m-go").disabled = true;
    try {
      const r = await ctx.api.post(`/api/projects/${encodeURIComponent(pid)}/merge`, { ids: p.picked.map((m) => m.id) });
      if (!ctx.alive()) return;
      d.moments = r.moments;
      selected.clear();
      render();
      const m = r.moment;
      toast({ title: `Merged ${m.members.length} moments`, detail: `${fmt.tenth(m.clip_start)} to ${fmt.tenth(m.clip_end)} · ${len(m.clip_start, m.clip_end)}`,
        actions: [{ label: "Trim it", href: `#/p/${encodeURIComponent(pid)}/m/${encodeURIComponent(m.id)}` }] });
      ctx.q(`[data-card="${m.id}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    } catch (e) {
      if (!ctx.alive()) return;
      toast({ title: "Not merged", detail: errText(e), kind: "failed" });
      renderMergeBar();
    }
  }

  function card(m) {
    const label = m.merged ? `${m.members.length} moments · ${m.kills} kill${m.kills === 1 ? "" : "s"}`
      : m.labels?.length ? m.labels.join(", ")
      : `${m.kills} kill${m.kills === 1 ? "" : "s"}${m.victims?.length ? " · " + m.victims.join(", ") : ""}`;
    const clip = clipFor(m);
    const trim = `#/p/${encodeURIComponent(pid)}/m/${encodeURIComponent(m.id)}`;
    const on = selected.has(String(m.id));
    return `<article class="moment${m.keep ? "" : " dropped"}${on ? " sel" : ""}${m.merged ? " merged" : ""}" data-card="${esc(m.id)}">
      <div class="thumbwrap"><a href="${trim}" aria-label="Trim moment ${m.id}"><img loading="lazy" alt=""
        src="/media/thumb/${encodeURIComponent(pid)}/m${String(m.id).padStart(2, "0")}.jpg" onerror="this.style.visibility='hidden'"></a>
        <label class="pick"><input type="checkbox" data-pick="${esc(m.id)}"${on ? " checked" : ""}><span class="sr">Select moment ${esc(m.id)} to merge</span></label>
        ${m.merged ? `<span class="pill accent mergedpill">Merged</span>` : ""}</div>
      <div class="meta">
        <div class="toolbar" style="gap:8px"><b class="mono">${fmt.time(m.start)}${m.merged ? ` to ${fmt.time(m.end)}` : ""}</b><span class="pill">${esc(label)}</span></div>
        <div class="small dim mono">clip ${fmt.tenth(m.clip_start)} to ${fmt.tenth(m.clip_end)} · ${len(m.clip_start, m.clip_end)}</div>
        ${clip ? `<div class="small ell" style="color:var(--good)">Cut · <a class="mono" href="#/exports?path=${encodeURIComponent(clip.path)}">${esc(clip.name)}</a></div>` : ""}
        <div class="acts">
          <button type="button" class="sm" data-keep="${esc(m.id)}" aria-pressed="${m.keep}">${m.keep ? "Drop" : "Keep"}</button>
          <a class="btn sm" href="${trim}">Trim</a>
          ${m.merged ? `<button type="button" class="sm quiet" data-split="${esc(m.id)}">Split</button>` : ""}</div>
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

  ctx.root.addEventListener("change", (e) => {
    const id = e.target.dataset?.pick;
    if (id === undefined) return;
    if (e.target.checked) selected.add(id); else selected.delete(id);
    e.target.closest(".moment").classList.toggle("sel", e.target.checked);
    renderMergeBar();
  });
  ctx.root.addEventListener("click", async (e) => {
    const s = e.target.closest("[data-split]");
    if (s) {
      try {
        const r = await ctx.api.post(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(s.dataset.split)}/split`);
        d.moments = r.moments;
        render();
        toast({ title: "Split back into its moments" });
      } catch (err) { if (ctx.alive()) toast({ title: "Not split", detail: errText(err), kind: "failed" }); }
      return;
    }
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
      args: { moments: keep, edl: true, fcpxml: true } });
    toast({ title: `Cutting ${keep.length} clip${keep.length === 1 ? "" : "s"}`, detail: p.name, actions: [{ label: "Jobs", href: "#/jobs" }] });
  };
  ctx.on("job", (j) => { if (j.project === pid) render(); });
  ctx.on("progress", (j) => { if (j.project === pid) render(); });
  ctx.on("project", (e) => { if (e.id === pid) reload().catch(() => {}); });
  render();
}
