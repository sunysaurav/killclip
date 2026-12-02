// Jobs: the one place jobs live. A failed job says what went wrong, how to fix it, and shows its log.
import { copy, errText, esc, fmt, gradeLabel, kindLabel, projectName, refreshState, state, toast } from "./core.js";

const FINISHED = ["done", "failed", "cancelled"];

function summary(j) {
  const a = j.args || {};
  if (j.kind === "detect") return a.no_ocr ? "find moments, names off" : "find moments";
  if (j.kind === "cut") return `${a.moments?.length || 0} clip${a.moments?.length === 1 ? "" : "s"}${a.grade && a.grade !== "none" ? " · " + gradeLabel(a.grade) : ""}${a.fcpxml ? " · FCPXML" : ""}`;
  if (j.kind === "short") return a.title || "untitled";
  if (j.kind === "beatsync") return `${a.projects?.length || 0} recording${a.projects?.length === 1 ? "" : "s"} · ${a.style || ""}`;
  if (j.kind === "captions") return "read the game's subtitles";
  return "";
}

export async function screenJobs(ctx, q) {
  let selected = q.get("id");
  let detail = null;       // { job, log } for the selected job

  ctx.root.innerHTML = `
    <header class="head">
      <div class="titles"><h1>Jobs</h1>
        <div class="dim">One queue for detect, cut, Short and montage. Jobs survive a restart. Nothing here changes the screen you are on.</div></div>
      <div class="grow"></div>
      <button type="button" id="clear">Clear finished</button>
      <button type="button" id="logs">Open logs folder</button>
    </header>
    <div class="counts" id="counts"></div>
    <div class="cols">
      <section class="main list" aria-label="Job list" id="list" style="gap:0"></section>
      <aside class="aside" id="detail" aria-label="Job detail"></aside>
    </div>`;

  const jobs = () => [...state.jobs.values()].sort((a, b) => b.created - a.created);

  function renderCounts() {
    const all = jobs(), day = Date.now() / 1000 - 86400;
    const n = (f) => all.filter(f).length;
    const failed = n((j) => j.state === "failed" && j.finished > day);
    const run = all.find((j) => j.state === "running");
    ctx.q("#counts").innerHTML = `
      <div><span class="th">Running</span><b>${n((j) => j.state === "running")}</b>
        <span class="small dim">${run ? esc(kindLabel(run.kind)) + (fmt.pct(run.progress) != null ? ` · ${fmt.pct(run.progress)}%` : "") : "idle"}</span></div>
      <div><span class="th">Queued</span><b>${n((j) => j.state === "queued")}</b><span class="small dim">one job at a time</span></div>
      <div class="${failed ? "bad" : ""}"><span class="th"${failed ? ' style="color:#ff8a8a"' : ""}>Failed today</span><b>${failed}</b>
        <span class="small dim">${failed ? "select one to see the fix" : "none"}</span></div>
      <div><span class="th">Done today</span><b>${n((j) => j.state === "done" && j.finished > day)}</b><span class="small dim">&nbsp;</span></div>`;
  }

  function renderList() {
    if (!ctx.alive()) return;
    renderCounts();
    const all = jobs();
    if (!all.length) {
      ctx.q("#list").innerHTML = `<div class="empty" style="border:0"><b>No jobs yet</b><div>Detect a recording from the Library to start one.</div></div>`;
      return;
    }
    ctx.q("#list").innerHTML = `<div class="row jobrow headrow" style="cursor:default"><div class="th">State</div><div class="th">Job</div>
        <div class="th">Source</div><div class="th">Progress</div><div class="th">Time</div><div></div></div>` +
      all.map((j) => {
        const pct = fmt.pct(j.progress);
        const prog = j.state === "running"
          ? `<div class="bar${pct == null ? " unknown" : ""}"><i style="width:${pct ?? 100}%"></i></div>
             <span class="small dim mono">${esc(j.progress?.stage || "starting")}${pct != null ? ` ${pct}%` : ""}</span>`
          : j.state === "failed" ? `<span class="small ell" style="color:#ff8a8a">${esc((j.error || "failed").split("\n")[0])}</span>`
          : j.state === "done" ? `<span class="small" style="color:var(--good)">Done</span>`
          : `<span class="small dim">${j.state === "queued" ? "Waiting" : "Cancelled"}</span>`;
        const acts = j.state === "running" || j.state === "queued"
          ? `<button type="button" class="sm" data-cancel="${esc(j.id)}">Cancel</button>`
          : j.state !== "done" ? `<button type="button" class="sm" data-retry="${esc(j.id)}">Retry</button>` : "";
        return `<div class="row jobrow${j.id === selected ? " sel" : ""}" data-sel="${esc(j.id)}" tabindex="0" role="button" aria-label="${esc(kindLabel(j.kind))} job, ${esc(j.state)}">
          <div style="display:flex;align-items:center;gap:8px"><span class="dot ${esc(j.state)}"></span>${esc(j.state[0].toUpperCase() + j.state.slice(1))}</div>
          <div class="ell"><div style="font-weight:600">${esc(kindLabel(j.kind))}</div><div class="small dim ell">${esc(summary(j))}</div></div>
          <div class="mono small ell">${esc(j.project ? projectName(j.project) : (j.args?.projects?.length ? `${j.args.projects.length} recordings` : ""))}</div>
          <div style="display:flex;flex-direction:column;gap:4px;min-width:0">${prog}</div>
          <div class="mono small dim">${fmt.took(j)}</div>
          <div style="display:flex;gap:6px;justify-content:flex-end">${acts}</div></div>`;
      }).join("");
  }

  async function loadDetail() {
    if (!selected) { detail = null; return renderDetail(); }
    try {
      detail = await ctx.api.get(`/api/jobs/${encodeURIComponent(selected)}`);
    } catch (e) {
      if (!ctx.alive()) return;
      detail = { error: errText(e) };
    }
    renderDetail();
  }

  function renderDetail() {
    if (!ctx.alive()) return;
    const box = ctx.q("#detail");
    if (!detail) {
      box.innerHTML = `<div class="panel tight"><div class="th">Details</div><div class="small dim">Select a job to see its log.</div></div>`;
      return;
    }
    if (detail.error) { box.innerHTML = `<div class="errcard">${esc(detail.error)}</div>`; return; }
    const j = { ...detail.job, ...state.jobs.get(detail.job.id) };
    const errLines = [j.error, j.trace].filter(Boolean).join("\n\n");
    box.innerHTML = `
      ${j.state === "failed" ? `<div class="errcard">
        <div style="display:flex;align-items:center;gap:10px"><span class="dot failed"></span><b>${esc(kindLabel(j.kind))} failed</b>
          <span class="mono small dim" style="margin-left:auto">${esc(fmt.date(j.finished))}</span></div>
        <div class="th">What went wrong</div><div class="wrap">${esc(j.error || "No message")}</div>
        <div class="th" style="color:var(--dim)">How to fix it</div><div>${esc(j.hint || "See the log below.")}</div>
        <div class="toolbar"><button type="button" class="primary" data-retry="${esc(j.id)}">Retry</button>
          <button type="button" id="copyerr">Copy error</button>
          ${j.log_file ? `<button type="button" class="quiet" id="openlog">Open log file</button>` : ""}</div></div>`
      : `<div class="panel tight"><div style="display:flex;align-items:center;gap:10px"><span class="dot ${esc(j.state)}"></span>
          <b>${esc(kindLabel(j.kind))}</b><span class="dim small">${esc(j.state)}</span>
          <span class="mono small dim" style="margin-left:auto">${esc(fmt.date(j.created))}</span></div>
          <dl class="facts"><dt>Source</dt><dd>${esc(j.project ? projectName(j.project) : "—")}</dd>
            <dt>Job</dt><dd>${esc(summary(j))}</dd><dt>Took</dt><dd>${esc(fmt.took(j) || "—")}</dd>
            ${resultFacts(j)}</dl>
          ${j.log_file ? `<div><button type="button" class="sm quiet" id="openlog">Open log file</button></div>` : ""}</div>`}
      <div class="panel tight">
        <div style="display:flex;align-items:center;gap:10px"><div class="th">Log</div>
          <span class="mono small dim ell">${esc(j.log_file || "")}</span></div>
        <pre class="log" id="log">${esc((detail.log || []).join("\n")) || (FINISHED.includes(j.state) ? "No log lines were kept for this job." : "No output yet.")}</pre>
      </div>`;
    const pre = ctx.q("#log");
    pre.scrollTop = 1e9;
    ctx.q("#copyerr")?.addEventListener("click", () => copy(errLines));
    ctx.q("#openlog")?.addEventListener("click", () => ctx.api.post("/api/reveal", { path: j.log_file })
      .catch((e) => toast({ title: "Could not open", detail: errText(e), kind: "failed" })));
  }

  function resultFacts(j) {
    const r = j.result || {};
    const link = (p) => `<a class="mono" href="#/exports?path=${encodeURIComponent(p)}">${esc(p.split("/").pop())}</a>`;
    if (j.kind === "detect" && j.state === "done") return `<dt>Found</dt><dd>${r.moments ?? 0} moments, ${r.kills ?? 0} kills</dd>`;
    if (j.kind === "cut" && r.clips?.length) return `<dt>Wrote</dt><dd>${r.clips.map(link).join("<br>")}</dd>`;
    if (j.kind === "short" && r.short) return `<dt>Wrote</dt><dd>${link(r.short)}</dd>`;
    if (j.kind === "beatsync" && r.montage) return `<dt>Wrote</dt><dd>${link(r.montage)}</dd>`;
    return "";
  }

  ctx.root.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-cancel],[data-retry],[data-sel]");
    if (!t) return;
    try {
      if (t.dataset.cancel) { e.stopPropagation(); await ctx.api.del(`/api/jobs/${encodeURIComponent(t.dataset.cancel)}`); return; }
      if (t.dataset.retry) {
        e.stopPropagation();
        const job = await ctx.api.post(`/api/jobs/${encodeURIComponent(t.dataset.retry)}/retry`);
        state.jobs.set(job.id, job);
        selected = job.id;
        history.replaceState(null, "", `#/jobs?id=${encodeURIComponent(job.id)}`);
        renderList();
        return loadDetail();
      }
      if (t.dataset.sel && t.dataset.sel !== selected) {
        selected = t.dataset.sel;
        history.replaceState(null, "", `#/jobs?id=${encodeURIComponent(selected)}`);
        renderList();
        loadDetail();
      }
    } catch (err) {
      if (ctx.alive()) toast({ title: "That did not work", detail: errText(err), kind: "failed" });
    }
  });
  ctx.root.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && e.target.dataset?.sel) { e.preventDefault(); e.target.click(); }
  });
  ctx.q("#clear").onclick = async () => {
    const r = await ctx.api.del("/api/jobs");
    for (const [id, j] of state.jobs) if (FINISHED.includes(j.state)) state.jobs.delete(id);
    if (selected && !state.jobs.has(selected)) { selected = null; detail = null; renderDetail(); }
    renderList();
    toast({ title: `Cleared ${r.cleared} finished job${r.cleared === 1 ? "" : "s"}` });
    refreshState().catch(() => {});
  };
  ctx.q("#logs").onclick = () => ctx.api.post("/api/reveal", { path: state.server.work + "/logs" })
    .catch((e) => toast({ title: "Could not open", detail: errText(e), kind: "failed" }));

  ctx.on("job", (j) => { renderList(); if (j.id === selected) loadDetail(); });
  ctx.on("progress", renderList);
  ctx.on("resync", () => { renderList(); loadDetail(); });
  ctx.on("log", ({ id, line }) => {
    if (id !== selected || !detail?.log) return;
    detail.log.push(line);
    const pre = ctx.q("#log");
    if (!pre) return;
    const atEnd = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 8;
    pre.textContent += (pre.textContent && pre.textContent !== "No output yet." ? "\n" : "") + line;
    if (atEnd) pre.scrollTop = 1e9;
  });
  renderList();
  await loadDetail();
}
