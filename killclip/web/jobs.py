"""Long jobs: one subprocess each, a queue of one, and progress pushed to the browser.

Detection on an hour of 4K takes minutes and a montage renders one encode per kill, so none of it can
run inside the request. It runs in a child process rather than a thread, for three specific reasons:

  * Cancel means `killpg`, which stops the ffmpeg underneath. A thread cannot interrupt a 60-second
    concat, and killing the Python side alone would orphan the decode.
  * `log.setup()` is called once per process, exactly as the CLI does it, so every job writes its own
    `logs/killclip-<timestamp>.log` and the handler-stacking in `log.py` is never reached.
  * `paths.home()` is resolved at import; passing KILLCLIP_HOME in the child's environment makes the
    child agree with the server without the library having to care.

The child speaks JSON Lines on stdout (progress, artifacts, the result) and logs on stderr, which is
already the INFO stream the author reads in a terminal, so it is forwarded to the browser verbatim.

Every job lives in work/jobs/<id>/: job.json (its state, rewritten on each change) and log.txt (the
lines the browser saw). The registry reloads them on start, so the Jobs screen survives a restart; a
job that was queued or running when the server stopped is marked failed, with Retry.
"""
import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time

from .. import paths
from . import store

log = logging.getLogger("killclip.web.jobs")

KINDS = ("detect", "thumbs", "cut", "captions", "short", "beatsync", "montage")
LOG_TAIL = 400

# What the user can do about a failure, matched on the error and its traceback. First match wins.
HINTS = (
    (("No space left",), "The disk is full. Free some space (work/cache and work/old-tests are safe to "
                         "empty), then Retry."),
    (("FileNotFoundError", "No such file", "does not exist"),
     "A file this job reads is missing. If the recording moved, put it back in Recordings/<Game>/ "
     "(or create the project again from the Library), then Retry."),
    (("torch", "panns", "killclip[sound]"),
     "Sound detection (GTA) needs PyTorch: run .venv/bin/pip install 'torch>=2.2', then Retry."),
    (("tesseract", "OcrError"), "Reading names needs tesseract: run brew install tesseract, then Retry."),
    (("Interrupted",), "The server stopped while this job ran. Press Retry to run it again."),
    (("name_template is not set",),
     "This game setting has no name template for this HUD. For a Battlefield 6 multiplayer recording, "
     "detect again with the game set to BF6 multiplayer; otherwise calibrate it (README, calibration)."),
)


def hint(error, trace=""):
    text = f"{error or ''}\n{trace or ''}"
    for needles, fix in HINTS:
        if any(n in text for n in needles):
            return fix
    return "See the log below for the full error, then Retry."


class Registry:
    def __init__(self, parallel=1):
        self.jobs = {}
        self.logs = {}
        self.lock = threading.Lock()
        self.queue = queue.Queue()
        self.subscribers = []
        self.running = {}
        self.load()
        for _ in range(parallel):
            threading.Thread(target=self._worker_loop, daemon=True).start()

    def load(self):
        """Read work/jobs/*/job.json back. Nothing is re-queued: a job cut off by a restart is failed,
        and the user decides whether to run it again."""
        root = os.path.join(store.work(), "jobs")
        if not os.path.isdir(root):
            return
        for jid in os.listdir(root):
            job = store.read_json(os.path.join(root, jid, "job.json"))
            if not job or job.get("id") != jid:
                continue
            self.jobs[jid] = job
            if job.get("state") in ("queued", "running"):
                job.update(state="failed", finished=job.get("finished") or time.time(),
                           error="Interrupted: the server stopped while this job was queued or running")
                job["hint"] = hint(job["error"])
                self._save(job)
            elif job.get("state") == "failed" and not job.get("hint"):
                job["hint"] = hint(job.get("error"), job.get("trace"))     # jobs from before hints existed

    # ---- subscribers -----------------------------------------------------------------------
    def subscribe(self):
        """A queue of events for one open page. Every page gets one, for as long as it is connected:
        an earlier cap of four silently starved older tabs, which stayed connected but never heard
        another event (a restart's reconnects alone could fill it)."""
        q = queue.Queue(maxsize=500)
        with self.lock:
            self.subscribers.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subscribers:
                self.subscribers.remove(q)

    def _emit(self, kind, payload):
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait((kind, payload))
            except queue.Full:
                pass

    # ---- the public surface ----------------------------------------------------------------
    def submit(self, kind, pid, args):
        jid = time.strftime("%Y%m%d-%H%M%S-") + kind + "-" + os.urandom(2).hex()
        job = {"id": jid, "kind": kind, "project": pid, "state": "queued", "args": args,
               "created": time.time(), "started": None, "finished": None,
               "progress": {}, "result": None, "error": None}
        with self.lock:
            self.jobs[jid] = job
            self.logs[jid] = []
        self._save(job)
        self._emit("job", job)
        self.queue.put(jid)
        return job

    def list(self):
        with self.lock:
            return sorted(self.jobs.values(), key=lambda j: j["created"], reverse=True)[:50]

    def get(self, jid):
        return self.jobs.get(jid)

    def tail(self, jid, n=120):
        if jid not in self.logs:                      # a job from before a restart: read its file
            try:
                with open(os.path.join(self._job_dir(jid), "log.txt"), errors="replace") as f:
                    self.logs[jid] = f.read().splitlines()[-LOG_TAIL:]
            except OSError:
                self.logs[jid] = []
        return self.logs.get(jid, [])[-n:]

    def retry(self, jid):
        """The same kind, project and arguments, as a new job."""
        job = self.jobs.get(jid)
        if not job:
            return None
        return self.submit(job["kind"], job.get("project"), job.get("args") or {})

    def clear_finished(self):
        """Forget done, failed and cancelled jobs, and their folders (work/ is scratch)."""
        import shutil
        with self.lock:
            gone = [j for j, job in self.jobs.items() if job["state"] in ("done", "failed", "cancelled")]
            for jid in gone:
                self.jobs.pop(jid, None)
                self.logs.pop(jid, None)
        for jid in gone:
            shutil.rmtree(self._job_dir(jid), ignore_errors=True)
        return len(gone)

    def cancel(self, jid):
        proc = self.running.get(jid)
        job = self.jobs.get(jid)
        if job and job["state"] == "queued":
            self._finish(job, "cancelled")
            return True
        if not proc:
            return False
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except ProcessLookupError:
            return False
        threading.Timer(5.0, self._sigkill, args=(proc,)).start()
        return True

    @staticmethod
    def _sigkill(proc):
        if proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass

    # ---- running ---------------------------------------------------------------------------
    def _job_dir(self, jid):
        return os.path.join(store.work(), "jobs", jid)

    def _save(self, job):
        if job["id"] not in self.jobs:            # cleared meanwhile: its folder is gone on purpose
            return
        store.write_json(os.path.join(self._job_dir(job["id"]), "job.json"), job)

    def _finish(self, job, state, error=None):
        # On disk first, then visible as finished: Clear finished only takes finished jobs, so it can
        # never remove a folder this is still writing into.
        final = dict(job, state=state, error=error, finished=time.time(),
                     hint=hint(error, job.get("trace")) if state == "failed" else None)
        self._save(final)
        with self.lock:
            job.update(final)
        self._emit("job", job)

    def _worker_loop(self):
        while True:
            jid = self.queue.get()
            job = self.jobs.get(jid)
            if not job or job["state"] != "queued":
                continue
            try:
                self._run(job)
            except Exception as e:
                log.exception("job %s crashed", jid)
                self._finish(job, "failed", f"{type(e).__name__}: {e}")

    def _run(self, job):
        jid = job["id"]
        jd = self._job_dir(jid)
        os.makedirs(jd, exist_ok=True)
        self._save(job)
        cwd = store.project_dir(job["project"]) if job["project"] else store.work()
        os.makedirs(cwd, exist_ok=True)
        # The child runs in the project directory, so a source checkout is no longer on sys.path:
        # hand it the package's parent explicitly. An installed wheel does not need this and is
        # unaffected, since site-packages is already importable.
        pkg_parent = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        pypath = os.pathsep.join(x for x in (pkg_parent, os.environ.get("PYTHONPATH")) if x)
        env = dict(os.environ, KILLCLIP_HOME=paths.home(), PYTHONUNBUFFERED="1",
                   PYTHONPATH=pypath, KILLCLIP_TMP=os.path.join(store.work(), "tmp"))
        os.makedirs(env["KILLCLIP_TMP"], exist_ok=True)
        proc = subprocess.Popen([sys.executable, "-m", "killclip.web.worker", jd],
                                cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)       # its own group, so cancel takes ffmpeg too
        self.running[jid] = proc
        job.update(state="running", started=time.time(), pid=proc.pid)
        self._save(job)
        self._emit("job", job)

        err = threading.Thread(target=self._read_log, args=(jid, proc.stderr), daemon=True)
        err.start()
        for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            t = msg.get("t")
            if t == "start":
                job["log_file"] = msg.get("log")
            elif t == "progress":
                job["progress"] = {k: v for k, v in msg.items() if k != "t"}
                self._emit("progress", dict(job["progress"], id=jid))
            elif t == "result":
                job["result"] = msg.get("data")
            elif t == "error":
                job["error"] = msg.get("message")
                job["trace"] = msg.get("trace")
            elif t == "artifact":
                self._emit("artifact", dict(msg, id=jid))
        code = proc.wait()
        err.join(timeout=2)
        self.running.pop(jid, None)
        if job.get("error"):
            self._finish(job, "failed", job["error"])
        elif code == 0:
            self._finish(job, "done")
        elif code in (-signal.SIGTERM, -signal.SIGKILL):
            self._finish(job, "cancelled")
        else:
            self._finish(job, "failed", f"exited {code}; see the log")
        if job["project"]:
            self._emit("project", {"id": job["project"]})

    def _read_log(self, jid, pipe):
        with open(os.path.join(self._job_dir(jid), "log.txt"), "a", encoding="utf-8") as keep:
            for raw in pipe:
                line = raw.decode("utf-8", "replace").rstrip()
                if not line:
                    continue
                keep.write(line + "\n")
                keep.flush()
                buf = self.logs.setdefault(jid, [])
                buf.append(line)
                del buf[:-LOG_TAIL]
                self._emit("log", {"id": jid, "line": line})


registry = Registry()
