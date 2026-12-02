// Library: every recording in the input folder, its status, and Detect as a panel on the same screen.
import { esc, fmt, gameLabel, gamePill, refreshState, state, tidy, toast, errText } from "./core.js";

export async function screenLibrary(ctx) {
  let data = await ctx.api.get("/api/library");
  if (!ctx.alive()) return;
  let filter = "all", query = "", detectFor = null;

  ctx.root.innerHTML = `
    <header class="head">
      <div class="titles"><h1>Recordings</h1><div class="dim" id="sub"></div></div>
      <div class="grow"></div>
      <div class="toolbar">
        <label class="sr" for="q">Search recordings</label>
        <input id="q" type="search" placeholder="Search name or game" style="width:220px">
        <button type="button" id="reveal">Open Recordings folder</button>
        <button type="button" id="rescan">Rescan</button>
      </div>
    </header>
    <div class="toolbar" id="chips"></div>
    <div id="banner"></div>
    <section class="list" aria-label="Recording list" id="table"></section>
    <aside class="panel" id="detect" hidden aria-label="Start detection"></aside>`;

  const running = (pid) => [...state.jobs.values()].find((j) => j.project === pid && j.kind === "detect"
    && (j.state === "running" || j.state === "queued"));
  const lastDetect = (pid) => [...state.jobs.values()].filter((j) => j.project === pid && j.kind === "detect")
    .sort((a, b) => b.created - a.created)[0];

  function status(r) {
    const p = r.project;
    if (r.missing) return `<div style="color:var(--warn)">Missing from its folder</div>
      <div class="small dim">Moments still open; cutting waits until it is back</div>`;
    const job = p && running(p.id);
    if (job) {
      const pct = fmt.pct(job.progress);
      return `<div class="small" style="display:flex;justify-content:space-between;gap:8px">
          <span>${job.state === "queued" ? "Queued" : "Detecting · " + esc(job.progress?.stage || "starting")}</span>
          <span class="mono">${pct != null ? pct + "%" : ""}</span></div>
        <div class="bar${pct == null ? " unknown" : ""}" style="margin-top:6px"><i style="width:${pct ?? 100}%"></i></div>`;
    }
    if (p?.has_events) return `<div>${p.moments} moments · ${p.kept} kept</div>
      <div class="small dim">${p.clips ? `${p.clips} clip${p.clips === 1 ? "" : "s"} cut` : "nothing cut yet"}</div>`;
    const last = p && lastDetect(p.id);
    if (last?.state === "failed") return `<div style="color:var(--bad)">Detect failed</div>
      <a class="small" href="#/jobs?id=${encodeURIComponent(last.id)}">See why</a>`;
    return `<div class="dim">Not scanned</div>`;
  }

  function action(r) {
    const p = r.project;
    if (p && running(p.id)) return `<a class="btn quiet" href="#/jobs?id=${encodeURIComponent(running(p.id).id)}">View job</a>`;
    if (p?.has_events) return `<a class="btn" href="#/p/${encodeURIComponent(p.id)}">Open</a>`;
    if (r.missing || r.error) return "";
    return `<button type="button" class="primary" data-detect="${esc(r.path)}">Detect</button>`;
  }

  function spec(r) {
    if (r.missing) return esc(r.path);
    if (r.error) return `<span style="color:var(--bad)">cannot read: ${esc(r.error)}</span>`;
    const ext = (r.path.split(".").pop() || "").toUpperCase();      // two files can share a name (.webm and .mp4)
    return [r.width && `${r.width}x${r.height}`, r.fps && `${r.fps.toFixed(2)} fps`, r.hdr ? "HDR" : "SDR",
      r.codec, ext, fmt.size(r.size)].filter(Boolean).map(esc).join(" · ");
  }

  function visible() {
    return data.recordings.filter((r) => {
      if (filter === "scan" && r.project?.has_events) return false;
      if (filter === "made" && !r.project?.clips) return false;
      if (!["all", "scan", "made"].includes(filter) && r.game !== filter) return false;
      if (query && !`${r.name} ${gameLabel(r.game)}`.toLowerCase().includes(query)) return false;
      return true;
    }).sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  }

  function renderTable() {
    if (!ctx.alive()) return;
    const n = data.recordings.length;
    ctx.q("#sub").innerHTML = data.input_missing ? "" :
      `${n} recording${n === 1 ? "" : "s"} in <span class="mono">${esc(tidy(data.input))}</span>. Detect once, then everything else works from the moments.`;
    ctx.q("#banner").innerHTML = data.input_missing ? `<div class="errcard"><div class="th">Input folder not found</div>
      <div class="mono wrap">${esc(data.input)}</div><div>Create it, or pick another one in Settings.</div>
      <div class="toolbar"><a class="btn sm primary" href="#/settings">Open Settings</a></div></div>` : "";
    const games = [...new Set(data.recordings.map((r) => r.game).filter(Boolean))].sort();
    ctx.q("#chips").innerHTML = [["all", "All games"], ...games.map((g) => [g, gameLabel(g)]),
      ["scan", "Not scanned"], ["made", "Has clips"]]
      .map(([k, label]) => `<button type="button" class="chip${filter === k ? " on" : ""}" data-filter="${esc(k)}">${esc(label)}</button>`).join("");
    const rows = visible();
    if (!n) {
      ctx.q("#table").innerHTML = data.input_missing ? "" : `<div class="empty" style="border:0">
        <b>No recordings yet</b>
        <div>Copy PS5 captures into <span class="mono">${esc(tidy(data.input))}/&lt;Game&gt;/</span>. They show up on the next rescan.</div>
        <div class="toolbar"><button type="button" class="primary" data-act="reveal">Open Recordings folder</button>
          <button type="button" data-act="rescan">Rescan</button></div></div>`;
      return;
    }
    ctx.q("#table").innerHTML = `<div class="row rec headrow"><div></div><div class="th">Recording</div><div class="th">Game</div>
        <div class="th">Length</div><div class="th">Status</div><div class="th">Last activity</div><div></div></div>` +
      (rows.length ? rows.map((r) => `
      <div class="row rec${r.missing ? " missing" : ""}">
        ${r.poster ? `<img class="poster" alt="" loading="lazy" src="/media/file?path=${encodeURIComponent(r.poster)}">` : `<div class="poster"></div>`}
        <div class="ell" style="display:flex;flex-direction:column;gap:3px">
          ${r.project?.has_events ? `<a href="#/p/${encodeURIComponent(r.project.id)}" class="ell" style="color:var(--ink);font-weight:600">${esc(r.name)}</a>`
            : `<span class="ell" style="font-weight:600">${esc(r.name)}</span>`}
          <span class="mono small dim ell">${spec(r)}</span></div>
        <div>${r.game ? gamePill(r.game) : `<span class="dim small">unknown</span>`}</div>
        <div class="mono">${fmt.time(r.duration)}</div>
        <div style="min-width:0">${status(r)}</div>
        <div class="small dim">${fmt.date(r.project ? Math.max(r.project.created || 0, lastDetect(r.project.id)?.finished || 0) : r.mtime)}</div>
        <div style="display:flex;justify-content:flex-end">${action(r)}</div>
      </div>`).join("") : `<div class="row"><div class="dim">Nothing matches this filter.</div></div>`);
  }

  function renderDetect() {
    const box = ctx.q("#detect");
    const r = data.recordings.find((x) => x.path === detectFor);
    box.hidden = !r;
    if (!r) return;
    const games = state.server.games;
    const sound = state.server.caps.sound;
    const pick = r.game && games.some((g) => g.game === r.game) ? r.game : games[0]?.game;
    const playerFor = (g) => state.server.settings.players[g] || games.find((x) => x.game === g)?.player || "";
    box.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;gap:20px;align-items:flex-end">
        <div style="flex:1 1 260px;min-width:0;display:flex;flex-direction:column;gap:6px">
          <b class="ell">Detect: ${esc(r.name)}</b>
          <div class="small dim">Runs as a job. Close this and keep working; the row shows its progress.</div>
        </div>
        <div class="field" style="flex:0 1 220px"><label for="d-game">Game</label>
          <select id="d-game">${games.map((g) => {
            const off = g.needs_sound && !sound;
            return `<option value="${esc(g.game)}"${g.game === pick ? " selected" : ""}${off ? " disabled" : ""}>${esc(gameLabel(g.game))}${off ? " (needs the sound extra)" : ""}</option>`;
          }).join("")}</select></div>
        <div class="field" style="flex:0 1 220px"><label for="d-player">Player name</label>
          <input id="d-player" value="${esc(playerFor(pick))}">
          <span class="small dim" id="d-player-note">From Settings; this recording only</span></div>
        <label class="check" style="flex:0 1 180px" id="d-ocr-wrap"><input id="d-ocr" type="checkbox" checked> Read victim names</label>
        <label class="check" style="flex:0 1 220px" id="d-subs-wrap" hidden><input id="d-subs" type="checkbox" checked> Conversations from the game's subtitles</label>
        <div class="toolbar"><button type="button" class="quiet" id="d-cancel">Cancel</button>
          <button type="button" class="primary" id="d-go">Start detect</button></div>
      </div>
      <div class="small" id="d-msg" style="color:var(--bad)"></div>`;
    const syncPlayer = () => {
      const g = games.find((x) => x.game === ctx.q("#d-game").value);
      const noFeed = g?.detector === "gta";
      ctx.q("#d-player").disabled = noFeed;
      ctx.q("#d-player").value = noFeed ? "" : playerFor(g?.game);
      ctx.q("#d-player-note").textContent = noFeed ? "Not used: GTA moments come from sound and subtitles" : "From Settings; this recording only";
      ctx.q("#d-ocr-wrap").hidden = noFeed;           // victim names are a kill-feed thing
      ctx.q("#d-subs-wrap").hidden = !noFeed;
      // a greyed-out option can still be the selected one (the folder picked it): never start a job that
      // is sure to fail, say what is missing instead
      const blocked = g?.needs_sound && !sound;
      ctx.q("#d-go").disabled = blocked;
      ctx.q("#d-msg").textContent = blocked
        ? "GTA finds moments by sound, which needs torch, and it is not installed here: run .venv/bin/pip install 'torch>=2.2', then reload this page." : "";
    };
    syncPlayer();
    ctx.q("#d-game").onchange = syncPlayer;
    ctx.q("#d-cancel").onclick = () => { detectFor = null; renderDetect(); };
    ctx.q("#d-go").onclick = async () => {
      const btn = ctx.q("#d-go");
      btn.disabled = true;
      const game = ctx.q("#d-game").value, player = ctx.q("#d-player").value.trim();
      try {
        let pid = r.project?.id;
        if (pid) await ctx.api.put(`/api/projects/${encodeURIComponent(pid)}`, { game, player });
        else pid = (await ctx.api.post("/api/projects", { video: r.path, game, player })).id;
        await ctx.api.post("/api/jobs", { kind: "detect", project: pid,
          args: { no_ocr: !ctx.q("#d-ocr").checked, no_subtitles: !ctx.q("#d-subs").checked } });
        toast({ title: "Detect started", detail: r.name, actions: [{ label: "Jobs", href: "#/jobs" }] });
        await refreshState();
        data = await ctx.api.get("/api/library");
        detectFor = null;
        renderDetect();
        renderTable();
      } catch (e) {
        if (!ctx.alive()) return;
        ctx.q("#d-msg").textContent = errText(e);
        btn.disabled = false;
      }
    };
    box.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  async function rescan() {
    data = await ctx.api.get("/api/library");
    renderTable();
  }
  const reveal = () => ctx.api.post("/api/reveal", { path: data.input }).catch((e) => toast({ title: "Could not open", detail: errText(e), kind: "failed" }));

  ctx.root.addEventListener("click", (e) => {
    const t = e.target.closest("[data-filter],[data-detect],[data-act]");
    if (!t) return;
    if (t.dataset.filter) { filter = t.dataset.filter; renderTable(); }
    if (t.dataset.detect) { detectFor = t.dataset.detect; renderDetect(); }
    if (t.dataset.act === "reveal") reveal();
    if (t.dataset.act === "rescan") rescan();
  });
  ctx.q("#q").addEventListener("input", (e) => { query = e.target.value.trim().toLowerCase(); renderTable(); });
  ctx.q("#rescan").onclick = rescan;
  ctx.q("#reveal").onclick = reveal;
  ctx.on("job", renderTable);
  ctx.on("progress", renderTable);
  ctx.on("project", () => rescan().catch(() => {}));
  ctx.on("resync", () => rescan().catch(() => {}));
  renderTable();
}
