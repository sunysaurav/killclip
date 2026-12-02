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
      <div class="toolbar" role="group" aria-label="Order" style="gap:4px">
        <button type="button" class="chip" data-order="rank">Best first</button>
        <button type="button" class="chip" data-order="time">In time order</button></div>
      <button type="button" class="sm" id="keepall">Keep all</button><button type="button" class="sm" id="dropall">Drop all</button></div>
    <div class="banner mergebar" id="mergebar" hidden></div>
    <section id="moments" aria-label="Moments"></section>`;
  const selected = new Set();
  // best first by default; the choice is remembered on this browser only
  let order = "rank";
  try { order = localStorage.getItem("killclip.order") || "rank"; } catch {}

  const detectJob = () => [...state.jobs.values()].find((j) => j.project === pid && j.kind === "detect"
    && (j.state === "running" || j.state === "queued"));
  // the file a cut of this moment writes (the server names it), so an older cut is never shown as this one
  const clipFor = (m) => (d.artifacts?.clips || []).find((c) => c.name === m.file);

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
    for (const b of ctx.qa("[data-order]")) b.classList.toggle("on", b.dataset.order === order);
    const shown = order === "rank" ? [...ms].sort((x, y) => (x.rank || 0) - (y.rank || 0)) : ms;
    ctx.q("#moments").innerHTML = ms.length ? `<div class="grid">${shown.map(card).join("")}</div>`
      : `<div class="empty"><b>No moments yet</b><div>${job ? "Detect is running." : "Run Detect to find them."}</div></div>`;
    renderMergeBar();
  }

  const dur = (s) => (s >= 60 ? fmt.time(s) : `${s.toFixed(1)} s`);
  const extent = (m) => m.span || m;                  // a merge's full extent, whichever way it is cut
  const pieces = (m) => (m.merged ? m.parts : [m]);

  // What a merge of the ticked moments would make (the server applies the same rule): everything from
  // the first ticked to the last, either as one piece of the recording or as the moments only.
  function mergePlan() {
    const picked = d.moments.filter((m) => selected.has(String(m.id)));
    if (!picked.length) return null;
    const lo = Math.min(...picked.map((m) => extent(m).clip_start)), hi = Math.max(...picked.map((m) => extent(m).clip_end));
    const inside = d.moments.filter((m) => extent(m).clip_end > lo && extent(m).clip_start < hi);
    const joined = inside.flatMap(pieces).reduce((n, x) => n + (x.clip_end - x.clip_start), 0);
    const count = inside.reduce((n, m) => n + m.members.length, 0);
    return { picked, lo, hi, inside, count, joined, kills: inside.reduce((n, m) => n + (m.kills || 0), 0) };
  }

  function renderMergeBar() {
    const bar = ctx.q("#mergebar"), p = mergePlan();
    bar.hidden = !p;
    if (!p) return;
    const ok = p.inside.length >= 2;
    bar.innerHTML = `<span class="dot running"></span>
      <div class="grow" style="min-width:0">${p.picked.length} ticked${ok
        ? ` · <b class="mono">${fmt.tenth(p.lo)}</b> to <b class="mono">${fmt.tenth(p.hi)}</b>, ${p.count} moments, ${p.kills} kill${p.kills === 1 ? "" : "s"}`
        : " · tick one more, or one further along, to merge"}</div>
      <button type="button" class="sm quiet" id="m-clear">Clear</button>
      <button type="button" class="sm" id="m-join"${ok ? "" : " disabled"} title="Only the moments, back to back, with hard cuts">Moments only (${dur(p.joined)})</button>
      <button type="button" class="sm primary" id="m-span"${ok ? "" : " disabled"} title="One continuous piece of the recording">Full recording (${dur(p.hi - p.lo)})</button>`;
    bar.querySelector("#m-clear").onclick = () => { selected.clear(); render(); };
    bar.querySelector("#m-span").onclick = () => doMerge("span");
    bar.querySelector("#m-join").onclick = () => doMerge("join");
  }

  async function doMerge(mode) {
    const p = mergePlan();
    if (!p || p.inside.length < 2) return;
    for (const b of ctx.qa("#mergebar button")) b.disabled = true;
    try {
      const r = await ctx.api.post(`/api/projects/${encodeURIComponent(pid)}/merge`, { ids: p.picked.map((m) => m.id), mode });
      if (!ctx.alive()) return;
      d.moments = r.moments;
      selected.clear();
      render();
      const m = r.moment;
      toast({ title: `Merged ${m.members.length} moments`, detail: `${mode === "join" ? "Moments only" : "Full recording"} · ${dur(m.length)}`,
        actions: mode === "span" ? [{ label: "Trim it", href: `#/p/${encodeURIComponent(pid)}/m/${encodeURIComponent(m.id)}` }] : [] });
      ctx.q(`[data-card="${m.id}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    } catch (e) {
      if (!ctx.alive()) return;
      toast({ title: "Not merged", detail: errText(e), kind: "failed" });
      renderMergeBar();
    }
  }

  function card(m) {
    const kills = `${m.kills} kill${m.kills === 1 ? "" : "s"}`;
    const talk = m.lines?.length ? `${m.lines.length} line${m.lines.length === 1 ? "" : "s"}` : "";
    const label = m.merged ? `${m.members.length} moments · ${talk || kills}`
      : m.kind === "dialogue" ? [m.labels.join(" + "), talk].join(" · ")
      : m.labels?.length ? m.labels.join(", ") : `${kills}${m.victims?.length ? " · " + m.victims.join(", ") : ""}`;
    const said = m.quote ? `<div class="small quote">“${esc(m.quote)}”</div>`
      : m.summary?.length ? `<div class="small dim">${esc(m.summary.slice(0, 2).join(" · "))}</div>` : "";
    const v = m.virality || {};
    const why = v.reasons?.length ? `<div class="small dim why">${esc(v.reasons.join(" · "))}</div>` : "";
    const tone = v.score >= 60 ? "hot" : v.score >= 35 ? "warm" : "cold";
    const clip = clipFor(m);
    const trimOf = (id, part) => `#/p/${encodeURIComponent(pid)}/m/${encodeURIComponent(id)}${part ? "?part=1" : ""}`;
    const join = m.merged && m.merge_mode === "join";
    const on = selected.has(String(m.id));
    const how = !m.merged ? `<div class="small dim mono">clip ${fmt.tenth(m.clip_start)} to ${fmt.tenth(m.clip_end)} · ${dur(m.length)}</div>`
      : join ? `<div class="small"><b>Moments only</b> · ${dur(m.length)} <span class="dim">(full recording would be ${dur(m.span.clip_end - m.span.clip_start)})</span></div>
          <details class="parts"><summary class="small dim">${m.parts.length} moments, each trimmable</summary>
            ${m.parts.map((x, i) => `<div class="part"><span class="mono small">${i + 1}. ${fmt.tenth(x.clip_start)} to ${fmt.tenth(x.clip_end)}</span>
              <span class="small dim">${dur(x.clip_end - x.clip_start)}</span><a class="btn sm quiet" href="${trimOf(x.id, true)}">Trim</a></div>`).join("")}
          </details>`
      : `<div class="small"><b>Full recording</b> · ${dur(m.length)} <span class="dim">(moments only would be ${dur(m.joined_length)})</span></div>
         <div class="small dim mono">clip ${fmt.tenth(m.clip_start)} to ${fmt.tenth(m.clip_end)}</div>`;
    return `<article class="moment${m.keep ? "" : " dropped"}${on ? " sel" : ""}${m.merged ? " merged" : ""}" data-card="${esc(m.id)}">
      <div class="thumbwrap"><a href="${join ? trimOf(m.parts[0].id, true) : trimOf(m.id)}" aria-label="Trim moment ${m.id}"><img loading="lazy" alt=""
        src="/media/thumb/${encodeURIComponent(pid)}/m${String(m.id).padStart(2, "0")}.jpg" onerror="this.style.visibility='hidden'"></a>
        <label class="pick"><input type="checkbox" data-pick="${esc(m.id)}"${on ? " checked" : ""}><span class="sr">Select moment ${esc(m.id)} to merge</span></label>
        ${m.merged ? `<span class="pill accent mergedpill">Merged</span>` : ""}</div>
      <div class="meta">
        <div class="toolbar" style="gap:8px"><span class="pill score ${tone}" title="Rank ${m.rank} by how likely it is to work as a Short">#${m.rank} · ${v.score ?? "?"}</span><b class="mono">${fmt.time(m.start)}${m.merged ? ` to ${fmt.time(m.end)}` : ""}</b><span class="pill">${esc(label)}</span></div>
        ${said}
        ${why}
        ${how}
        ${clip ? `<div class="small ell" style="color:var(--good)">Cut · <a class="mono" href="#/exports?path=${encodeURIComponent(clip.path)}">${esc(clip.name)}</a></div>` : ""}
        <div class="acts">
          <button type="button" class="sm" data-keep="${esc(m.id)}" aria-pressed="${m.keep}">${m.keep ? "Drop" : "Keep"}</button>
          ${join ? "" : `<a class="btn sm" href="${trimOf(m.id)}">Trim</a>`}
          ${m.merged ? `<button type="button" class="sm" data-mode="${esc(m.id)}" data-to="${join ? "span" : "join"}">${join
            ? `Use full recording (${dur(m.span.clip_end - m.span.clip_start)})` : `Use moments only (${dur(m.joined_length)})`}</button>
            <button type="button" class="sm quiet" data-split="${esc(m.id)}">Split</button>` : ""}</div>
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
    const o = e.target.closest("[data-order]");
    if (!o) return;
    order = o.dataset.order;
    try { localStorage.setItem("killclip.order", order); } catch {}
    render();
  });
  ctx.root.addEventListener("change", (e) => {
    const id = e.target.dataset?.pick;
    if (id === undefined) return;
    if (e.target.checked) selected.add(id); else selected.delete(id);
    e.target.closest(".moment").classList.toggle("sel", e.target.checked);
    renderMergeBar();
  });
  ctx.root.addEventListener("click", async (e) => {
    const mo = e.target.closest("[data-mode]");
    if (mo) {
      try {
        await ctx.api.put(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(mo.dataset.mode)}`, { merge_mode: mo.dataset.to });
        await reload();
        toast({ title: mo.dataset.to === "join" ? "Now cut as the moments only" : "Now cut as the full recording" });
      } catch (err) { if (ctx.alive()) toast({ title: "Not switched", detail: errText(err), kind: "failed" }); }
      return;
    }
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
  ctx.on("resync", () => reload().catch(() => {}));
  render();
}
