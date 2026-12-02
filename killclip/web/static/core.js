// Shared by every screen: the API, the state the server pushes, formatting, toasts, the confirm box.
// Imports nothing, so screens and app.js can all import it without cycles.

export const $ = (sel, root = document) => root.querySelector(sel);

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

export const api = {
  get(path, signal) { return this.go("GET", path, null, signal); },
  post(path, body, signal) { return this.go("POST", path, body || {}, signal); },
  put(path, body, signal) { return this.go("PUT", path, body || {}, signal); },
  del(path, signal) { return this.go("DELETE", path, null, signal); },
  async go(method, path, body, signal) {
    const r = await fetch(path, {
      method, signal,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : null,
    });
    const out = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(out.error || `${r.status} ${path}`);
    return out;
  },
};

// server: the last /api/state; jobs: every job by id, kept current by the event stream
export const state = { server: null, jobs: new Map() };

export async function refreshState() {
  state.server = await api.get("/api/state");
  for (const j of state.server.jobs) state.jobs.set(j.id, { ...state.jobs.get(j.id), ...j });
  emit("state", state.server);
}

// ---- a tiny event bus, fed by the server's event stream --------------------------------------
const listeners = new Map();
export function on(kind, fn) {
  if (!listeners.has(kind)) listeners.set(kind, new Set());
  listeners.get(kind).add(fn);
  return () => listeners.get(kind).delete(fn);
}
export function emit(kind, data) {
  for (const fn of [...(listeners.get(kind) || [])]) {
    try { fn(data); } catch (e) { console.error(kind, e); }
  }
}

export function go(hash) { location.hash = hash; }

// /Users/me/Documents/Videos -> ~/Documents/Videos, for display only
export function tidy(path) {
  const h = state.server?.user_home;
  return h && path && (path === h || path.startsWith(h + "/")) ? "~" + path.slice(h.length) : path || "";
}

export const media = (path) => `/media/file?path=${encodeURIComponent(path)}`;
export const still = (path, t = 1) => `/api/still?path=${encodeURIComponent(path)}&t=${t}`;

export const fmt = {
  time(s) {
    if (s == null || isNaN(s)) return "";
    s = Math.max(0, s);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = Math.floor(s % 60);
    const mm = String(m).padStart(h ? 2 : 1, "0"), ss = String(r).padStart(2, "0");
    return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
  },
  tenth(s) { return s == null ? "" : `${fmt.time(s)}.${Math.floor((s % 1) * 10)}`; },
  size(b) {
    if (!b) return "";
    const u = ["B", "KB", "MB", "GB"]; let i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return `${b.toFixed(i > 1 ? 1 : 0)} ${u[i]}`;
  },
  date(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000), now = new Date();
    const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === now.toDateString()) return `Today ${hm}`;
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return `Yesterday ${hm}`;
    return d.toLocaleDateString([], { day: "numeric", month: "short" });
  },
  took(job) {
    const a = job.started, b = job.finished || (job.state === "running" ? Date.now() / 1000 : null);
    if (!a || !b) return "";
    const s = Math.round(b - a);
    return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  },
  pct(p) { return p && p.total ? Math.min(100, Math.round((p.done / p.total) * 100)) : null; },
};

// ---- names the page shows -------------------------------------------------------------------
const GAME_LABEL = { gta: "GTA 6", "marvel-rivals": "Marvel Rivals", "battlefield-6": "Battlefield 6",
  "battlefield-6-mp": "BF6 multiplayer" };
export const gameLabel = (g) => GAME_LABEL[g] || g || "Unknown game";
export const gamePill = (g) => `<span class="pill g-${esc(g)}">${esc(gameLabel(g))}</span>`;

const GRADE_LABEL = { none: "As recorded", natural: "Natural SDR", vivid: "Vivid SDR" };
export const gradeLabel = (g) => GRADE_LABEL[g] || g;
export function gradeOptions(selected) {
  const sel = selected || state.server?.settings?.colour || "none";
  return (state.server?.grades || ["none"]).map((g) =>
    `<option value="${esc(g)}"${g === sel ? " selected" : ""}>${esc(gradeLabel(g))}</option>`).join("");
}

const KIND_LABEL = { detect: "Detect", cut: "Cut", captions: "Read captions", short: "Short",
  beatsync: "Montage", montage: "Montage", thumbs: "Thumbnails" };
export const kindLabel = (k) => KIND_LABEL[k] || k;

export function projectName(pid) {
  const p = state.server?.projects?.find((x) => x.id === pid);
  return p ? p.name : pid;
}

// ---- toasts ---------------------------------------------------------------------------------
// actions: [{ label, href }] or [{ label, run }]. Done toasts go after 8 s; failures stay.
export function toast({ title, detail = "", kind = "done", actions = [] }) {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = `<span class="dot ${kind}"></span>
    <div class="txt"><div><b>${esc(title)}</b></div><div class="ell">${esc(detail)}</div></div>`;
  for (const a of actions) {
    const b = document.createElement(a.href ? "a" : "button");
    b.className = "btn sm";
    b.textContent = a.label;
    if (a.href) b.href = a.href;
    b.onclick = () => { if (a.run) a.run(); el.remove(); };
    el.append(b);
  }
  const x = document.createElement("button");
  x.className = "sm quiet"; x.type = "button"; x.textContent = "×"; x.setAttribute("aria-label", "Dismiss");
  x.onclick = () => el.remove();
  el.append(x);
  box.append(el);
  while (box.children.length > 4) box.firstElementChild.remove();
  if (kind !== "failed") setTimeout(() => el.remove(), 8000);
  return el;
}

export async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast({ title: "Copied", detail: text }); }
  catch { toast({ title: "Could not copy", detail: text, kind: "failed" }); }
}

// An in-page confirm, never a browser dialog. Resolves true when the user confirms.
export function confirmBox(title, body, ok = "Move to Trash") {
  const d = $("#confirm");
  $("#confirm-title").textContent = title;
  $("#confirm-body").textContent = body;
  $("#confirm-ok").textContent = ok;
  d.returnValue = "";
  d.showModal();
  return new Promise((resolve) => d.addEventListener("close", () => resolve(d.returnValue === "yes"), { once: true }));
}

// Resolves with the job once it is done, failed or cancelled. Reads the event stream, no polling.
export function waitForJob(jid, signal) {
  return new Promise((resolve, reject) => {
    const finished = (j) => ["done", "failed", "cancelled"].includes(j?.state);
    if (finished(state.jobs.get(jid))) return resolve(state.jobs.get(jid));
    const off = on("job", (j) => { if (j.id === jid && finished(j)) { off(); resolve(state.jobs.get(jid)); } });
    signal?.addEventListener("abort", () => { off(); reject(new DOMException("left the screen", "AbortError")); });
  });
}

export const errText = (e) => (e && e.message) || String(e);
