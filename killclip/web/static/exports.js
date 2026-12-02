// Exports: every file made under the output folder, playable, with Reveal, Copy path and Delete (to Trash).
import { confirmBox, copy, errText, esc, fmt, media, still, tidy, toast } from "./core.js";

const TYPES = [["all", "All"], ["video", "Finished videos"], ["clip", "Kill clips"], ["short", "Shorts"],
  ["montage", "Montages"], ["timeline", "Timelines"]];
const TYPE_LABEL = { video: "Finished video", clip: "Clip", short: "Short", montage: "Montage", timeline: "Timeline", other: "File" };

export async function screenExports(ctx, q) {
  let data = await ctx.api.get("/api/exports");
  if (!ctx.alive()) return;
  let type = "all", game = "all", selected = q.get("path");

  ctx.root.innerHTML = `
    <header class="head">
      <div class="titles"><h1>Exports</h1>
        <div class="dim toolbar" style="gap:8px">Every video, clip and montage in the output folder, newest first.
          <span class="mono" style="color:var(--ink)">${esc(tidy(data.output))}</span>
          <button type="button" class="sm quiet" id="reveal-root">Reveal</button></div></div>
      <div class="grow"></div>
      <label class="sr" for="game">Filter by game</label><select id="game"></select>
      <button type="button" id="refresh">Refresh</button>
    </header>
    <div class="toolbar" id="tabs"></div>
    <div class="cols">
      <section class="main" aria-label="Export list"><div class="tiles" id="tiles"></div></section>
      <aside class="aside" aria-label="Now playing"><div class="panel tight sticky" id="player"></div></aside>
    </div>`;

  const items = () => data.items.filter((x) => (type === "all" || x.type === type) && (game === "all" || x.game === game));

  function renderFilters() {
    const games = [...new Set(data.items.map((x) => x.game).filter(Boolean))].sort();
    ctx.q("#game").innerHTML = [["all", "All games"], ...games.map((g) => [g, g])]
      .map(([v, l]) => `<option value="${esc(v)}"${v === game ? " selected" : ""}>${esc(l)}</option>`).join("");
    const inGame = data.items.filter((x) => game === "all" || x.game === game);
    ctx.q("#tabs").innerHTML = TYPES.map(([k, l]) => {
      const n = k === "all" ? inGame.length : inGame.filter((x) => x.type === k).length;
      return (n || k === "all") ? `<button type="button" class="chip${type === k ? " on" : ""}" data-type="${k}">${esc(l)} (${n})</button>` : "";
    }).join("");
  }

  function thumb(x) {
    const isVideo = x.duration != null;
    const img = x.thumbnail ? media(x.thumbnail) : isVideo ? still(x.path, Math.min(1, (x.duration || 2) / 2)) : null;
    return `<div class="thumb">${img ? `<img alt="" loading="lazy" src="${esc(img)}">` : esc(TYPE_LABEL[x.type])}
      <span class="pill">${esc(TYPE_LABEL[x.type] || "File")}${x.width && x.height > x.width ? " · 9:16" : ""}${x.hdr ? " · HDR" : ""}</span>
      ${isVideo ? `<span class="len">${fmt.time(x.duration)}</span>` : ""}</div>`;
  }

  function renderTiles() {
    if (!ctx.alive()) return;
    const list = items();
    ctx.q("#tiles").innerHTML = list.length ? list.map((x) => `
      <article class="tile${x.path === selected ? " sel" : ""}" data-pick="${esc(x.path)}" tabindex="0" aria-label="Play ${esc(x.name)}">
        ${thumb(x)}
        <div style="display:flex;flex-direction:column;gap:3px;min-width:0">
          <b class="ell">${esc(x.name)}</b>
          <span class="mono small dim wrap">${esc(x.folder)} · ${fmt.size(x.size)} · ${fmt.date(x.mtime)}</span></div>
      </article>`).join("")
      : `<div class="empty" style="grid-column:1/-1"><b>Nothing here yet</b><div>Cut a clip from a recording and it shows up here.</div></div>`;
  }

  function renderPlayer() {
    if (!ctx.alive()) return;
    const box = ctx.q("#player");
    const x = data.items.find((i) => i.path === selected);
    if (!x) {
      box.innerHTML = `<div class="th">Now playing</div><div class="small dim">Pick a file to play it here.</div>`;
      return;
    }
    const isVideo = x.duration != null;
    box.innerHTML = `
      <div class="th">Now playing</div>
      ${isVideo ? `<div class="player"><video controls preload="metadata" src="${esc(media(x.path))}"></video></div>
        <div class="small" id="cantplay" hidden style="color:var(--warn)">This browser cannot play this file${x.hdr ? " (10-bit HDR)" : ""}. Reveal it in Finder to play it in QuickTime.</div>` : ""}
      <b class="wrap">${esc(x.name)}</b>
      <dl class="facts">
        <dt>Type</dt><dd>${esc(TYPE_LABEL[x.type] || "File")}</dd>
        ${x.game ? `<dt>Game</dt><dd>${esc(x.game)}</dd>` : ""}
        ${isVideo ? `<dt>Picture</dt><dd>${x.width}x${x.height} · ${esc(x.codec || "")} · ${x.hdr ? "HDR" : "SDR"}</dd>
          <dt>Length</dt><dd class="mono">${fmt.time(x.duration)}</dd>` : ""}
        <dt>Size</dt><dd>${fmt.size(x.size)}</dd>
        <dt>Made</dt><dd>${esc(fmt.date(x.mtime))}</dd>
        ${x.thumbnail ? `<dt>Thumbnail</dt><dd class="mono small">${esc(x.thumbnail.split("/").pop())}</dd>` : ""}
        <dt>Path</dt><dd class="mono small">${esc(tidy(x.path))}</dd>
      </dl>
      <div class="toolbar"><button type="button" id="p-reveal">Reveal in Finder</button>
        <button type="button" id="p-copy">Copy path</button>
        <button type="button" class="danger" id="p-del">Delete</button></div>
      <div class="small dim">Delete asks once, names the file and moves it to the Trash, never a hard delete.</div>`;
    box.querySelector("video")?.addEventListener("error", () => { box.querySelector("#cantplay").hidden = false; });
    box.querySelector("#p-reveal").onclick = () => ctx.api.post("/api/reveal", { path: x.path })
      .catch((e) => toast({ title: "Could not reveal", detail: errText(e), kind: "failed" }));
    box.querySelector("#p-copy").onclick = () => copy(x.path);
    box.querySelector("#p-del").onclick = async () => {
      if (!await confirmBox(`Delete ${x.name}?`, `It moves to the Trash, so this can be undone from Finder. ${x.path}`)) return;
      try {
        await ctx.api.post("/api/trash", { path: x.path });
        toast({ title: "Moved to Trash", detail: x.name });
        data.items = data.items.filter((i) => i.path !== x.path);
        selected = null;
        history.replaceState(null, "", "#/exports");
        renderFilters(); renderTiles(); renderPlayer();
      } catch (e) {
        if (ctx.alive()) toast({ title: "Could not delete", detail: errText(e), kind: "failed" });
      }
    };
  }

  function renderAll() { renderFilters(); renderTiles(); renderPlayer(); }

  ctx.root.addEventListener("click", (e) => {
    const t = e.target.closest("[data-type],[data-pick]");
    if (!t) return;
    if (t.dataset.type) { type = t.dataset.type; renderFilters(); renderTiles(); }
    if (t.dataset.pick) {
      selected = t.dataset.pick;
      history.replaceState(null, "", `#/exports?path=${encodeURIComponent(selected)}`);
      renderTiles(); renderPlayer();
    }
  });
  ctx.root.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && e.target.dataset?.pick) { e.preventDefault(); e.target.click(); }
  });
  ctx.q("#game").onchange =(e) => { game = e.target.value; type = "all"; renderFilters(); renderTiles(); };
  ctx.q("#refresh").onclick = async () => { data = await ctx.api.get("/api/exports"); renderAll(); };
  ctx.q("#reveal-root").onclick = () => ctx.api.post("/api/reveal", { path: data.output })
    .catch((e) => toast({ title: "Could not reveal", detail: errText(e), kind: "failed" }));
  // a finished job may have written a file: pick it up without moving the user
  const refetch = async () => {
    try { data = await ctx.api.get("/api/exports"); renderFilters(); renderTiles(); } catch {}
  };
  ctx.on("job", (j) => { if (j.state === "done") refetch(); });
  ctx.on("resync", refetch);
  renderAll();
  ctx.q(".tile.sel")?.scrollIntoView({ block: "nearest" });
}
