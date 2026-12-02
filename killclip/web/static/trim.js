// Trim: in and out anywhere in the recording.
//
// The player plays the recording itself, only between in and out. Two strips sit under it: the whole
// recording (drag a handle anywhere, click to look somewhere) and a zoomed one around the clip for
// fine work. While a handle is dragged the player shows the exact frame under it. Strip pictures are
// separate small tiles, fetched one per <img> and cached on the server, so the screen is usable at
// once and the strips fill in within a second or two.
import { errText, esc, fmt, media, tidy, toast, waitForJob } from "./core.js";

const TILE_PX = 96;                      // on-screen width of one strip tile
const MIN_LEN = 0.5;                     // shortest clip, seconds
const tileUrl = (video, t) => `/api/tile?path=${encodeURIComponent(video)}&t=${t.toFixed(1)}&w=192`;
const tc = (t) => fmt.tenth(t);

function parseTime(s) {                  // "31:16.8", "1:02:03.4" or plain seconds
  const parts = String(s).trim().split(":");
  if (!parts[0] || parts.length > 3) return null;
  const nums = parts.map(Number);
  if (nums.some((n) => isNaN(n) || n < 0)) return null;
  return nums.reduce((a, b) => a * 60 + b, 0);
}

// part: one moment inside a moments-only merge, trimmed on its own (its in and out are its own; the
// merge is cut from the Recording page).
export async function screenTrim(ctx, pid, mid, part = false) {
  const d = await ctx.api.get(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(mid)}/trim${part ? "?part=1" : ""}`);
  if (!ctx.alive()) return;
  const q = ctx.q, m = d.moment, dur = d.duration, video = d.video;
  const back = `#/p/${encodeURIComponent(pid)}`;
  if (!part && m.merged && m.merge_mode === "join") {        // nothing to trim as a whole: trim its moments
    ctx.root.innerHTML = `
      <nav class="crumbs" aria-label="Breadcrumb"><a href="#/">Library</a><span>/</span><a href="${back}">${esc(d.project.name)}</a></nav>
      <div class="panel"><div class="th">Moments only</div>
        <div>This merged clip joins ${m.parts.length} moments back to back. Trim each one:</div>
        ${m.parts.map((x, i) => `<div class="toolbar"><span class="mono">${i + 1}. ${tc(x.clip_start)} to ${tc(x.clip_end)}</span>
          <a class="btn sm" href="#/p/${encodeURIComponent(pid)}/m/${encodeURIComponent(x.id)}?part=1">Trim</a></div>`).join("")}
        <div class="small dim">Or switch it to the full recording on the Recording page to trim it as one piece.</div>
        <div><a class="btn" href="${back}">Back to moments</a></div></div>`;
    return;
  }
  const kills = d.moments.flatMap((x) => x.kill_times || []).filter((t) => t != null);
  const label = m.labels?.length ? m.labels.join(", ") : `${m.kills} kill${m.kills === 1 ? "" : "s"}`;
  const clipName = m.file;                // the server names it, exactly as the cut will
  let tIn = m.clip_start, tOut = m.clip_end;
  let saved = [tIn, tOut];
  let zoom = [0, dur];

  const field = (k, name) => `
    <div class="field"><label for="t-${k}">${name}</label>
      <div class="toolbar" style="gap:6px"><input id="t-${k}" class="mono" style="width:112px" autocomplete="off">
        <button type="button" class="sm" data-nudge="${k}" data-d="-1">−1s</button>
        <button type="button" class="sm" data-nudge="${k}" data-d="-0.1">−.1</button>
        <button type="button" class="sm" data-nudge="${k}" data-d="0.1">+.1</button>
        <button type="button" class="sm" data-nudge="${k}" data-d="1">+1s</button>
        <button type="button" class="sm quiet" data-here="${k}">At playhead</button></div></div>`;

  ctx.root.innerHTML = `
    <nav class="crumbs" aria-label="Breadcrumb"><a href="#/">Library</a><span>/</span>
      <a href="#/p/${encodeURIComponent(pid)}">${esc(d.project.name)}</a><span>/</span>
      <span style="color:var(--ink)">Trim: moment ${esc(m.id)}${part ? " (in a merged clip)" : ""}</span></nav>
    <header class="head">
      <div class="titles"><h1>Trim</h1>
        <div class="dim">${esc(label)} at ${tc(m.start)}. In and out can sit anywhere in the ${fmt.time(dur)}: drag the pink handles, type a time, or press I and O while it plays.</div></div>
      <div class="grow"></div>
      <a class="btn quiet" href="#/p/${encodeURIComponent(pid)}">Back to moments</a>
      <span class="small dim" id="savestate"></span>
      <button type="button" id="save">Save</button>
      ${part ? "" : `<button type="button" class="primary" id="cut"${d.video_exists ? "" : " disabled"}>Cut clip</button>`}
    </header>
    ${d.video_exists ? "" : `<div class="banner warn"><span class="dot" style="background:var(--warn)"></span>
      <div class="grow">The recording is not at <span class="mono">${esc(tidy(video))}</span>. Put it back to play and cut it.</div></div>`}
    <div class="cols">
      <section class="main" aria-label="Player and strips">
        <div class="player trim"><video id="vid" preload="auto" playsinline src="${esc(media(video))}"></video></div>
        <div class="small" id="noplay" hidden style="color:var(--warn)">This browser cannot play the recording (Chrome can). The strips and the cut still work.</div>
        <div class="toolbar">
          <button type="button" class="primary" id="play" style="min-width:150px">Play in to out</button>
          <label class="check"><input type="checkbox" id="loop"> Loop</label>
          <span class="mono" id="now"></span>
          <div class="grow"></div>
          <button type="button" class="sm" id="setin">Set in here <kbd>I</kbd></button>
          <button type="button" class="sm" id="setout">Set out here <kbd>O</kbd></button>
        </div>
        <div class="panel tight">
          <div class="toolbar"><div class="th">Whole recording</div>
            <span class="small dim">Drag a handle anywhere. Click to look at that spot, then Set in or out there.</span></div>
          <div class="tstrip" id="ov"></div>
          <div class="toolbar" style="margin-top:6px"><div class="th">Around the clip</div><span class="small dim mono" id="zlabel"></span>
            <div class="grow"></div>
            <button type="button" class="sm" id="zin">Zoom in</button><button type="button" class="sm" id="zout">Zoom out</button>
            <button type="button" class="sm quiet" id="zfit">Fit the clip</button></div>
          <div class="tstrip tall" id="zm"></div>
        </div>
      </section>
      <aside class="aside" aria-label="In and out">
        <div class="panel">
          <div class="th">In and out</div>
          ${field("in", "In")}${field("out", "Out")}
          <dl class="facts"><dt>Length</dt><dd class="mono" id="len"></dd><dt>Kills inside</dt><dd class="mono" id="kin"></dd></dl>
          <div><button type="button" class="sm quiet" id="reset">Reset to detected (${tc(d.detected.clip_start)} to ${tc(d.detected.clip_end)})</button></div>
          <div class="small dim">Keys: Space plays, I and O set in and out at the playhead, arrows step 1 s (Shift: 0.1 s).</div>
        </div>
        ${part ? `<div class="panel tight"><div class="th">Part of a merged clip</div>
          <div class="small dim">This moment plays inside a moments-only clip. Save its in and out here, then cut the merged clip from the Recording page.</div>
          <div><a class="btn sm" href="${back}">Back to the merged clip</a></div></div>` : `<div class="panel tight">
          <div class="th">Output</div>
          <div class="small dim">Cut as recorded: the same picture, with the recording's own ${d.hdr ? "HDR" : "SDR"} colour.</div>
          <div class="small dim">Will write</div>
          <div class="mono small wrap">${esc(tidy(d.out_dir + "/" + clipName))}</div>
        </div>`}
        <div id="last"></div>
      </aside>
    </div>`;

  const vid = q("#vid"), ov = q("#ov"), zm = q("#zm");

  // ---- strips --------------------------------------------------------------------------------
  const pos = (el, t) => ((t - el._t0) / (el._t1 - el._t0)) * 100;
  const timeAt = (el, clientX) => {
    const r = el.getBoundingClientRect();
    return el._t0 + Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * (el._t1 - el._t0);
  };

  function build(el, t0, t1, overview) {
    el._t0 = t0; el._t1 = t1;
    const n = Math.max(6, Math.round(el.clientWidth / TILE_PX));
    const times = Array.from({ length: n }, (_, i) => t0 + ((i + 0.5) * (t1 - t0)) / n);
    const inView = (t) => t >= t0 && t <= t1;
    el.innerHTML = `<div class="tiles">${times.map((t) => `<img alt="" draggable="false" src="${esc(tileUrl(video, t))}">`).join("")}</div>
      ${overview ? d.moments.map((x) => `<div class="om${x.keep ? "" : " off"}" style="left:${pos(el, x.clip_start)}%;width:${Math.max(0.2, pos(el, x.clip_end) - pos(el, x.clip_start))}%"></div>`).join("") : ""}
      ${kills.filter(inView).map((t) => `<div class="kt" style="left:${pos(el, t)}%"></div>`).join("")}
      <div class="shade l"></div><div class="shade r"></div><div class="sel"></div>
      <div class="hd" data-h="in" title="In"></div><div class="hd" data-h="out" title="Out"></div>
      <div class="ph"></div><div class="tip" hidden></div>`;
    layout(el);
  }

  function layout(el) {
    if (!el._t1) return;
    const a = pos(el, tIn), b = pos(el, tOut);
    const ca = Math.max(0, Math.min(100, a)), cb = Math.max(0, Math.min(100, b));
    el.querySelector(".shade.l").style.cssText = `left:0;width:${ca}%`;
    el.querySelector(".shade.r").style.cssText = `left:${cb}%;right:0`;
    el.querySelector(".sel").style.cssText = `left:${ca}%;width:${Math.max(0, cb - ca)}%`;
    const [hi, ho] = el.querySelectorAll(".hd");
    hi.style.left = a + "%"; hi.hidden = a < 0 || a > 100;
    ho.style.left = b + "%"; ho.hidden = b < 0 || b > 100;
    const p = pos(el, vid.currentTime || 0);
    const ph = el.querySelector(".ph");
    ph.style.left = p + "%"; ph.hidden = p < 0 || p > 100;
  }

  const layoutAll = () => { layout(ov); layout(zm); };

  function fitZoom() {
    const pad = Math.max(5, (tOut - tIn) * 0.6);
    setZoom(tIn - pad, tOut + pad);
  }
  function setZoom(a, b) {
    const span = Math.min(dur, Math.max(4, b - a));
    let z0 = Math.max(0, a), z1 = z0 + span;
    if (z1 > dur) { z1 = dur; z0 = Math.max(0, dur - span); }
    zoom = [z0, z1];
    q("#zlabel").textContent = `${tc(z0)} to ${tc(z1)} · ${(z1 - z0).toFixed(1)} s`;
    build(zm, z0, z1, false);
  }
  const clipInZoom = () => tIn >= zoom[0] && tOut <= zoom[1];

  function wire(el, overview) {
    let drag = null;
    el.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      el.setPointerCapture(e.pointerId);
      const h = e.target.closest(".hd");
      drag = h ? h.dataset.h : "seek";
      if (!h) seekTo(timeAt(el, e.clientX));
      e.preventDefault();
    });
    el.addEventListener("pointermove", (e) => {
      const t = timeAt(el, e.clientX);
      const tip = el.querySelector(".tip");
      tip.hidden = false;
      tip.textContent = tc(t);
      tip.style.left = pos(el, t) + "%";
      if (drag === "in") setIn(t, true);
      else if (drag === "out") setOut(t, true);
      else if (drag === "seek") seekTo(t);
    });
    el.addEventListener("pointerleave", () => { el.querySelector(".tip").hidden = true; });
    const end = () => {
      if (overview && (drag === "in" || drag === "out") && !clipInZoom()) fitZoom();
      drag = null;
    };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
  }

  // ---- in, out and the fields ------------------------------------------------------------------
  const r1 = (t) => Math.round(t * 10) / 10;
  const clamp = (t) => Math.max(0, Math.min(dur, t));

  // fromDrag: a handle cannot cross the other one. Otherwise (keys, buttons, fields) setting in past
  // out moves the whole clip there, keeping its length, so "mark it somewhere else" is one press.
  function setIn(t, fromDrag) {
    t = r1(clamp(t));
    if (fromDrag) tIn = Math.min(t, tOut - MIN_LEN);
    else if (t > tOut - MIN_LEN) { const len = tOut - tIn; tIn = t; tOut = r1(Math.min(dur, t + len)); tIn = Math.min(tIn, tOut - MIN_LEN); }
    else tIn = t;
    changed("in", fromDrag);
  }
  function setOut(t, fromDrag) {
    t = r1(clamp(t));
    if (fromDrag) tOut = Math.max(t, tIn + MIN_LEN);
    else if (t < tIn + MIN_LEN) { const len = tOut - tIn; tOut = t; tIn = r1(Math.max(0, t - len)); tOut = Math.max(tOut, tIn + MIN_LEN); }
    else tOut = t;
    changed("out", fromDrag);
  }
  function changed(which, fromDrag) {
    seekTo(which === "in" ? tIn : tOut);
    if (!fromDrag && !clipInZoom()) fitZoom();
    layoutAll();
    fields();
  }

  function fields() {
    for (const [k, v] of [["in", tIn], ["out", tOut]]) {
      const el = q("#t-" + k);
      if (document.activeElement !== el) el.value = tc(v);
    }
    q("#len").textContent = `${(tOut - tIn).toFixed(1)} s`;
    const n = kills.filter((t) => t >= tIn && t <= tOut).length;
    q("#kin").textContent = `${n} kill${n === 1 ? "" : "s"}`;
    const dirty = r1(tIn) !== r1(saved[0]) || r1(tOut) !== r1(saved[1]);
    q("#savestate").textContent = dirty ? "Not saved" : "Saved";
    q("#savestate").style.color = dirty ? "var(--warn)" : "";
  }

  for (const k of ["in", "out"]) {
    const el = q("#t-" + k);
    const commit = () => {
      const t = parseTime(el.value);
      if (t == null) { el.value = tc(k === "in" ? tIn : tOut); return; }
      (k === "in" ? setIn : setOut)(t, false);
    };
    el.addEventListener("change", commit);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter") { commit(); el.blur(); } });
  }

  // ---- the player: plays in to out only ----------------------------------------------------------
  let seeking = false, want = null;
  function seekTo(t) {
    want = clamp(t);
    if (!seeking) flush();
  }
  function flush() {
    if (want == null || vid.readyState < 1) return;
    seeking = true;
    vid.currentTime = want;
    want = null;
    layoutAll();
    showNow();
  }
  vid.addEventListener("loadedmetadata", () => { if (want == null) want = tIn; flush(); });
  vid.addEventListener("seeked", () => { seeking = false; flush(); showNow(); layoutAll(); });
  vid.addEventListener("error", () => { q("#noplay").hidden = false; });

  function showNow() {
    const t = vid.currentTime || 0;
    q("#now").textContent = `${tc(t)}  ·  ${t >= tIn && t <= tOut ? `${(t - tIn).toFixed(1)} s into the clip` : "outside the clip"}`;
  }
  function tick() {
    if (!ctx.alive()) return;
    if (!vid.paused && vid.currentTime >= tOut) {
      if (q("#loop").checked) vid.currentTime = tIn;
      else { vid.pause(); vid.currentTime = tOut; }
    }
    showNow();
    layoutAll();
    if (!vid.paused) requestAnimationFrame(tick);
  }
  vid.addEventListener("play", () => { q("#play").textContent = "Pause"; requestAnimationFrame(tick); });
  vid.addEventListener("pause", () => { q("#play").textContent = "Play in to out"; showNow(); });
  function toggle() {
    if (!vid.paused) return vid.pause();
    if (vid.currentTime < tIn - 0.05 || vid.currentTime >= tOut - 0.05) vid.currentTime = tIn;
    vid.play().catch((e) => toast({ title: "Cannot play", detail: errText(e), kind: "failed" }));
  }
  q("#play").onclick = toggle;
  vid.addEventListener("click", toggle);
  ctx.signal.addEventListener("abort", () => { vid.pause(); vid.removeAttribute("src"); vid.load(); });

  // ---- buttons and keys --------------------------------------------------------------------------
  q("#setin").onclick = () => setIn(vid.currentTime, false);
  q("#setout").onclick = () => setOut(vid.currentTime, false);
  ctx.root.addEventListener("click", (e) => {
    const n = e.target.closest("[data-nudge],[data-here]");
    if (!n) return;
    const k = n.dataset.nudge || n.dataset.here;
    const t = n.dataset.here ? vid.currentTime : (k === "in" ? tIn : tOut) + parseFloat(n.dataset.d);
    (k === "in" ? setIn : setOut)(t, !n.dataset.here);
    if (!clipInZoom()) fitZoom();
  });
  q("#zin").onclick = () => { const c = (zoom[0] + zoom[1]) / 2, s = (zoom[1] - zoom[0]) / 2; setZoom(c - s / 2, c + s / 2); };
  q("#zout").onclick = () => { const c = (zoom[0] + zoom[1]) / 2, s = (zoom[1] - zoom[0]) * 2; setZoom(c - s / 2, c + s / 2); };
  q("#zfit").onclick = fitZoom;
  q("#reset").onclick = () => {
    tIn = d.detected.clip_start; tOut = d.detected.clip_end;
    fitZoom(); seekTo(tIn); layoutAll(); fields();
  };
  document.addEventListener("keydown", (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    // a focused button or link keeps Space and Enter for itself; I, O and the arrows still work
    if (/^(BUTTON|A)$/.test(e.target.tagName) && (e.key === " " || e.key === "Enter")) return;
    const step = e.shiftKey ? 0.1 : 1;
    const keys = {
      " ": toggle, i: () => setIn(vid.currentTime, false), o: () => setOut(vid.currentTime, false),
      ArrowLeft: () => seekTo(vid.currentTime - step), ArrowRight: () => seekTo(vid.currentTime + step),
      Home: () => seekTo(tIn), End: () => seekTo(tOut),
    };
    const fn = keys[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (fn) { e.preventDefault(); fn(); }
  }, { signal: ctx.signal });
  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { build(ov, 0, dur, true); setZoom(...zoom); }, 200);
  }, { signal: ctx.signal });

  // ---- save and cut -------------------------------------------------------------------------------
  const save = async () => {
    await ctx.api.put(`/api/projects/${encodeURIComponent(pid)}/moments/${encodeURIComponent(mid)}`, { clip_start: tIn, clip_end: tOut, part });
    saved = [tIn, tOut];
    fields();
  };
  q("#save").onclick = () => save().catch((e) => toast({ title: "Not saved", detail: errText(e), kind: "failed" }));

  function showLast(path, note = "") {
    q("#last").innerHTML = `<div class="panel tight"><div class="th">Last cut</div>
      <div class="mono small wrap">${esc(path.split("/").pop())}</div>${note}
      <div class="toolbar"><a class="btn sm" href="#/exports?path=${encodeURIComponent(path)}">Play in Exports</a>
        <a class="btn sm quiet" href="#/short?clip=${encodeURIComponent(path)}">Make a Short</a></div></div>`;
  }
  if (d.clip) showLast(d.clip);

  if (q("#cut")) q("#cut").onclick = async () => {
    const btn = q("#cut");
    btn.disabled = true;
    q("#last").innerHTML = `<div class="panel tight"><div class="loading" style="padding:0"><span class="spin"></span>Cutting ${(tOut - tIn).toFixed(1)} s… it keeps going if you leave.</div></div>`;
    try {
      await save();
      const job = await ctx.api.post("/api/jobs", { kind: "cut", project: pid,
        args: { moments: [{ ...m, clip_start: tIn, clip_end: tOut }] } });
      const done = await waitForJob(job.id, ctx.signal);
      if (!ctx.alive()) return;
      btn.disabled = false;
      if (done.state !== "done") {
        q("#last").innerHTML = `<div class="errcard"><div class="th">Cut ${esc(done.state)}</div><div>${esc(done.error || "")}</div>
          <a class="btn sm" href="#/jobs?id=${encodeURIComponent(done.id)}">See the job</a></div>`;
        return;
      }
      showLast(done.result.clips[0], `<div class="small" style="color:var(--good)">Written, ${(tOut - tIn).toFixed(1)} s</div>`);
    } catch (e) {
      if (!ctx.alive() || e.name === "AbortError") return;
      btn.disabled = false;
      q("#last").innerHTML = `<div class="errcard"><div>${esc(errText(e))}</div></div>`;
    }
  };

  // ---- go ------------------------------------------------------------------------------------------
  wire(ov, true);
  wire(zm, false);
  build(ov, 0, dur, true);
  fitZoom();
  fields();
  showNow();
}
