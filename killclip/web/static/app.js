// The frame: router, sidebar, event stream, toasts for finished jobs. No build step.
//
// Every screen gets a ctx: its own root element, an AbortSignal, and alive(). Moving to another
// screen detaches the old root, aborts its requests and drops its event listeners, so a late
// response can never paint over the screen you moved to, and nothing navigates on its own.
import { $, api, emit, errText, esc, fmt, kindLabel, on, projectName, refreshState, state, tidy, toast } from "./core.js";
import { screenExports } from "./exports.js";
import { screenJobs } from "./jobs.js";
import { screenLibrary } from "./library.js";
import { screenRecording } from "./recording.js";
import { screenMontage, screenShort } from "./screens.js";
import { screenSettings } from "./settings.js";
import { screenTrim } from "./trim.js";

const view = $("#view");

const ROUTES = [
  [/^#\/p\/([^/]+)\/m\/([^/]+)$/, "lib", (ctx, m, q) => screenTrim(ctx, m[1], m[2], q.get("part") === "1")],
  [/^#\/p\/([^/]+)$/, "lib", (ctx, m) => screenRecording(ctx, m[1])],
  [/^#\/jobs$/, "jobs", (ctx, m, q) => screenJobs(ctx, q)],
  [/^#\/exports$/, "exports", (ctx, m, q) => screenExports(ctx, q)],
  [/^#\/settings$/, "settings", (ctx) => screenSettings(ctx)],
  [/^#\/short$/, "short", (ctx, m, q) => screenShort(ctx, q.get("clip"))],
  [/^#\/montage$/, "montage", (ctx) => screenMontage(ctx)],
  [/^#\/?$/, "lib", (ctx) => screenLibrary(ctx)],
];

let seq = 0;
let current = null;

async function route() {
  const my = ++seq;
  current?.abort();
  const ctl = new AbortController();
  current = ctl;
  const [path, query] = (location.hash || "#/").split("?");
  const q = new URLSearchParams(query || "");
  let hit = ROUTES.find(([re]) => re.test(path)) || ROUTES[ROUTES.length - 1];
  const [re, nav, render] = hit;
  for (const id of ["lib", "jobs", "exports", "settings", "short", "montage"])
    $("#nav-" + id).classList.toggle("on", id === nav);

  const root = document.createElement("section");
  root.className = "screen";
  root.innerHTML = `<div class="loading"><span class="spin"></span>Loading…</div>`;
  view.replaceChildren(root);
  const ctx = {
    root, signal: ctl.signal,
    alive: () => my === seq && !ctl.signal.aborted,
    q: (sel) => root.querySelector(sel),
    qa: (sel) => [...root.querySelectorAll(sel)],
    on(kind, fn) { const off = on(kind, fn); ctl.signal.addEventListener("abort", off); return off; },
    api: {
      get: (p) => api.get(p, ctl.signal), post: (p, b) => api.post(p, b, ctl.signal),
      put: (p, b) => api.put(p, b, ctl.signal), del: (p) => api.del(p, ctl.signal),
    },
  };
  try {
    await render(ctx, path.match(re) || [], q);
  } catch (e) {
    if (!ctx.alive() || e.name === "AbortError") return;
    root.innerHTML = `<div class="errcard"><div class="th">This screen could not load</div>
      <div>${esc(errText(e))}</div>
      <div class="toolbar"><button class="sm" id="again">Try again</button><a class="btn sm quiet" href="#/">Library</a></div></div>`;
    root.querySelector("#again").onclick = route;
  }
}

// ---- sidebar -----------------------------------------------------------------------------
function renderSide() {
  const s = state.server?.settings;
  if (s) { $("#f-in").textContent = tidy(s.input); $("#f-out").textContent = tidy(s.output); }
  const jobs = [...state.jobs.values()];
  const live = jobs.filter((j) => j.state === "running" || j.state === "queued");
  const pill = $("#jobs-pill");
  const running = live.filter((j) => j.state === "running").length;
  pill.hidden = !live.length;
  pill.textContent = running ? `${running} running` : `${live.length} queued`;
  const run = jobs.find((j) => j.state === "running");
  const box = $("#running");
  box.hidden = !run;
  if (run) {
    const pct = fmt.pct(run.progress);
    box.innerHTML = `<div class="th">Running</div>
      <div class="small ell">${esc(kindLabel(run.kind))}${run.project ? " · " + esc(projectName(run.project)) : ""}</div>
      <div class="bar${pct == null ? " unknown" : ""}"><i style="width:${pct ?? 100}%"></i></div>
      <div class="small dim">${esc(run.progress?.stage || "starting")}${pct != null ? ` · ${pct}%` : ""}
        ${live.length > 1 ? ` · ${live.length - 1} queued` : ""}</div>`;
  }
}

// ---- finished jobs raise a toast; they never change the screen ------------------------------
function jobToast(j) {
  const r = j.result || {};
  if (j.state === "failed") {
    return toast({ kind: "failed", title: `${kindLabel(j.kind)} failed`, detail: (j.error || "").split("\n")[0],
      actions: [{ label: "Details", href: `#/jobs?id=${encodeURIComponent(j.id)}` }] });
  }
  if (j.state !== "done") return;
  const exportsLink = (p) => `#/exports?path=${encodeURIComponent(p)}`;
  if (j.kind === "detect")
    return toast({ title: "Detect finished", detail: `${projectName(j.project)} · ${r.moments ?? 0} moments, ${r.kills ?? 0} kills`,
      actions: j.project ? [{ label: "Open", href: `#/p/${encodeURIComponent(j.project)}` }] : [] });
  if (j.kind === "cut" && r.clips?.length)
    return toast({ title: `Cut ${r.clips.length} clip${r.clips.length === 1 ? "" : "s"}`, detail: r.clips[0].split("/").pop(),
      actions: [{ label: "Play", href: exportsLink(r.clips[0]) }] });
  if (j.kind === "short" && r.short)
    return toast({ title: "Short written", detail: r.short.split("/").pop(), actions: [{ label: "Play", href: exportsLink(r.short) }] });
  if (j.kind === "beatsync" && r.montage)
    return toast({ title: "Montage written", detail: r.montage.split("/").pop(), actions: [{ label: "Play", href: exportsLink(r.montage) }] });
  toast({ title: `${kindLabel(j.kind)} finished` });
}

// ---- the event stream ----------------------------------------------------------------------
function listen() {
  const es = new EventSource("/api/events");
  es.addEventListener("job", (e) => {
    const j = JSON.parse(e.data);
    const prev = state.jobs.get(j.id);
    state.jobs.set(j.id, { ...prev, ...j });
    renderSide();
    if (prev && prev.state !== j.state && ["done", "failed"].includes(j.state)) jobToast(state.jobs.get(j.id));
    emit("job", state.jobs.get(j.id));
  });
  es.addEventListener("progress", (e) => {
    const p = JSON.parse(e.data);
    const j = state.jobs.get(p.id);
    if (j) { j.progress = p; renderSide(); emit("progress", j); }
  });
  es.addEventListener("log", (e) => emit("log", JSON.parse(e.data)));
  es.addEventListener("project", async (e) => {
    const data = JSON.parse(e.data);
    await refreshState().catch(() => {});
    renderSide();
    emit("project", data);
  });
  es.onerror = () => {};   // EventSource reconnects on its own
  // After a reconnect (the server restarted, or the Mac slept) events may have been missed: read the
  // state again and let the screen refresh its data. Screens listen for "resync"; the route is kept,
  // so nothing unsaved (a trim in progress) is lost.
  let connected = false;
  es.onopen = async () => {
    if (connected) {
      await refreshState().catch(() => {});
      renderSide();
      emit("resync", {});
    }
    connected = true;
  };
}

on("state", renderSide);
window.addEventListener("hashchange", route);

try {
  await refreshState();
} catch (e) {
  view.innerHTML = `<div class="errcard"><div class="th">The server did not answer</div><div>${esc(errText(e))}</div>
    <div class="small">Is <span class="mono">killclip ui</span> still running?</div></div>`;
}
renderSide();
listen();
await route();
