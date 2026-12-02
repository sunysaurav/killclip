// Settings: folders, player name per game, default colour, and what this Mac has installed.
import { errText, esc, gameLabel, gradeLabel, refreshState, state, tidy, toast } from "./core.js";

export async function screenSettings(ctx) {
  let s = await ctx.api.get("/api/settings");
  if (!ctx.alive()) return;

  function render() {
    const st = state.server, caps = st.caps, locked = s.locked || {};
    const lockNote = (k) => locked[k] ? `<span class="small" style="color:var(--warn)">Set by $${esc(locked[k])}; change it there.</span>` : "";
    ctx.root.innerHTML = `
      <header class="head">
        <div class="titles"><h1>Settings</h1>
          <div class="dim">Saved to <span class="mono" style="color:var(--ink)">${esc(tidy(st.work))}/settings.json</span>. Environment variables win when set, and show here as read-only.</div></div>
        <div class="grow"></div>
        <button type="button" class="quiet" id="discard">Discard</button>
        <button type="button" class="primary" id="save">Save settings</button>
      </header>
      <div id="msg"></div>
      <div class="cols">
        <div class="main">
          <section class="panel" aria-label="Folders">
            <div class="th">Folders</div>
            <div class="field"><label for="s-in">Input: recordings are listed from here, one subfolder per game</label>
              <input id="s-in" class="mono" value="${esc(s.input)}"${locked.input ? " disabled" : ""}>${lockNote("input")}</div>
            <div class="field"><label for="s-out">Output: everything made goes here</label>
              <input id="s-out" class="mono" value="${esc(s.output)}"${locked.output ? " disabled" : ""}>${lockNote("output")}</div>
            <div style="display:grid;grid-template-columns:auto 1fr;gap:4px 14px;padding:10px 12px;border-radius:8px;background:var(--bg);font-size:13px">
              <span class="mono dim">Recordings/&lt;Game&gt;/</span><span class="small dim">raw PS5 captures</span>
              <span class="mono dim">&lt;Game&gt;/&lt;date&gt; &lt;title&gt;/</span><span class="small dim">one finished video, its thumbnail and cover</span>
              <span class="mono dim">&lt;Game&gt;/Kill clips/&lt;recording&gt;/</span><span class="small dim">clips, kills.fcpxml, shorts/, montage/</span>
              <span class="mono dim">&lt;Game&gt;/Montages/</span><span class="small dim">montages pooled from several recordings</span>
            </div>
            <div class="small dim">Game folders: ${Object.values(st.game_folders).filter((v, i, a) => a.indexOf(v) === i).map(esc).join(", ")}. Caches and logs stay in <span class="mono">${esc(tidy(st.work))}</span>, which is safe to empty.</div>
          </section>
          <section class="panel" aria-label="Games and players">
            <div class="toolbar"><div class="th">Games and players</div>
              <div class="small dim">The name the detector looks for in the kill feed. A recording can override it on the Detect panel.</div></div>
            ${st.games.map((g) => {
              const gta = g.detector === "gta";
              return `<div style="display:grid;grid-template-columns:150px minmax(0,1fr) 170px;gap:12px;align-items:center">
                <span class="pill g-${esc(g.game)}" style="justify-self:start">${esc(gameLabel(g.game))}</span>
                <input data-player="${esc(g.game)}" aria-label="${esc(gameLabel(g.game))} player name"
                  value="${esc(s.players[g.game] || "")}" placeholder="${gta ? "not used: GTA has no kill feed" : esc(g.player ? "config: " + g.player : "not set")}"${gta ? " disabled" : ""}>
                <span class="mono small dim">${esc(g.game)}.json</span></div>`;
            }).join("")}
          </section>
        </div>
        <div class="aside">
          <section class="panel" aria-label="Colour">
            <div class="th">Colour</div>
            <div class="field"><label for="s-colour">Colour for cuts and montages</label>
              <select id="s-colour">${st.grades.map((g) => `<option value="${esc(g)}"${g === s.colour ? " selected" : ""}>${esc(gradeLabel(g))}${g === "none" ? " (no grade)" : ""}</option>`).join("")}</select></div>
            <div class="small dim">As recorded keeps the picture and its HDR or SDR tags exactly as the console wrote them. HDR to SDR for Shorts happens in Resolve's colour management, never a LUT.</div>
          </section>
          <section class="panel" aria-label="Tools">
            <div class="th">Tools on this Mac</div>
            <dl class="facts">
              <dt class="mono">ffmpeg</dt><dd>${caps.ffmpeg ? `<span style="color:var(--good)">${esc(caps.ffmpeg)}</span> · encoder ${esc(caps.encoder || "none")}` : `<span style="color:var(--bad)">missing</span>: brew install ffmpeg`}</dd>
              <dt class="mono">tesseract</dt><dd>${caps.ocr ? `<span style="color:var(--good)">ok</span> · kill feed names and game captions` : `<span style="color:var(--bad)">missing</span>: brew install tesseract`}</dd>
              <dt class="mono">torch</dt><dd>${caps.sound ? `<span style="color:var(--good)">ok</span> · GTA sound detection` : `<span style="color:var(--warn)">not installed</span>: GTA needs it; .venv/bin/pip install 'killclip[sound]'`}</dd>
            </dl>
            ${caps.trouble?.length ? `<div class="small" style="color:var(--warn)">${caps.trouble.map(esc).join("<br>")}</div>` : ""}
          </section>
          <section class="panel tight" aria-label="Environment">
            <div class="th">Environment</div>
            <div class="small dim">These win over this page when set: <span class="mono">KILLCLIP_OUT</span> (output), <span class="mono">KILLCLIP_VIDEOS</span> (input), <span class="mono">KILLCLIP_WORK</span>, <span class="mono">KILLCLIP_ENCODER</span>, <span class="mono">KILLCLIP_PLAYER</span>.
              ${Object.keys(locked).length ? `Set now: <span class="mono">${Object.values(locked).map(esc).join(", ")}</span>.` : "None of the folder ones is set."}</div>
          </section>
        </div>
      </div>`;

    ctx.q("#discard").onclick = render;
    ctx.q("#save").onclick = save;
  }

  async function save() {
    const body = { colour: ctx.q("#s-colour").value, players: {} };
    for (const el of ctx.qa("[data-player]")) if (!el.disabled) body.players[el.dataset.player] = el.value.trim();
    if (!s.locked?.input) body.input = ctx.q("#s-in").value.trim();
    if (!s.locked?.output) body.output = ctx.q("#s-out").value.trim();
    ctx.q("#save").disabled = true;
    try {
      s = await ctx.api.put("/api/settings", body);
      await refreshState();
      if (!ctx.alive()) return;
      render();
      toast({ title: "Settings saved" });
    } catch (e) {
      if (!ctx.alive()) return;
      ctx.q("#msg").innerHTML = `<div class="errcard"><div class="th">Not saved</div><div>${esc(errText(e))}</div></div>`;
      ctx.q("#save").disabled = false;
    }
  }

  render();
}
