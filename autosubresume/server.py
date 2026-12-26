"""The local server: serves the page and does the work when you click buttons.

It only listens on your own computer (127.0.0.1), and every request must carry a
secret key that only the page knows, so other websites can't use it.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import traceback
import uuid
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_NAME, ai, github_save, profiles, tailor
from .docx_writer import write_cover_letter, write_resume
from .settings import ROOT, hint, load_settings, save_settings

WEB = ROOT / "web"
STATIC = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "application/javascript"), "/avatar.png": ("avatar.png", "image/png"),
          "/logo.png": ("logo.png", "image/png")}


class UserError(Exception):
    """Something the user can fix; shown as-is."""


def safe_filename(text: str) -> str:
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", text or "")
    return re.sub(r"\s+", " ", text).strip(" .")[:90]


def unique_path(folder: Path, base: str, suffix: str = ".docx") -> Path:
    path, n = folder / f"{base}{suffix}", 2
    while path.exists():
        path, n = folder / f"{base} ({n}){suffix}", n + 1
    return path


def open_path(path: Path) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def choose_folder() -> str:
    """Show the computer's own 'choose folder' window. Returns '' if cancelled."""
    prompt = "Choose where Auto Sub Resume saves your resumes"
    try:
        if sys.platform == "darwin":
            script = f'POSIX path of (choose folder with prompt "{prompt}")'
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
            return r.stdout.strip() if r.returncode == 0 else ""
        code = ("import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); "
                "r.attributes('-topmost', True); "
                f"print(f.askdirectory(title={prompt!r}) or '')")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=600)
        return r.stdout.strip()
    except Exception:
        return ""


class App:
    def __init__(self):
        self.key = secrets.token_urlsafe(24)
        self.jobs: dict = {}
        self.runs: dict = {}
        self.lock = threading.Lock()

    # ---------- background jobs (so the page can show progress) ----------
    def start_job(self, fn) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = {"status": "running", "log": [], "result": None, "error": None}
        with self.lock:
            self.jobs[job_id] = job

        def run():
            try:
                job["result"] = fn(job["log"].append)
                job["status"] = "done"
            except (ai.AIError, github_save.GitHubError, UserError, ValueError) as e:
                job["error"], job["status"] = str(e), "error"
            except Exception as e:  # unexpected: show something useful, keep details in the terminal
                traceback.print_exc()
                job["error"], job["status"] = f"Something went wrong: {e}", "error"

        threading.Thread(target=run, daemon=True).start()
        return job_id

    # ---------- state for the page ----------
    def state(self) -> dict:
        s = load_settings()
        return {
            "settings": {
                "provider": s["provider"],
                "keys": {p: hint(k) for p, k in s["keys"].items()},
                "models": s["models"],
                "output_dir": s["output_dir"],
                "github_token": hint(s["github_token"]),
                "github_repo": s["github_repo"],
                "ollama_url": s["ollama_url"],
            },
            "providers": ai.PROVIDERS,
            "profiles": profiles.list_profiles(),
            "prompt": profiles.PROFILE_PROMPT,
            "app_name": APP_NAME,
        }

    def save_settings(self, body: dict) -> dict:
        updates = {}
        for k in ("provider", "output_dir", "github_repo"):
            if k in body:
                updates[k] = body[k]
        if body.get("ollama_url"):
            updates["ollama_url"] = ai.local_url(body["ollama_url"])  # local addresses only
        if body.get("provider") and body["provider"] not in ai.PROVIDERS:
            raise UserError("Unknown AI provider.")
        if isinstance(body.get("keys"), dict):  # only overwrite keys the user actually typed
            updates["keys"] = {p: v for p, v in body["keys"].items() if v}
        if isinstance(body.get("models"), dict):
            updates["models"] = body["models"]
        if body.get("github_token"):
            updates["github_token"] = body["github_token"]
        if body.get("clear_github_token"):
            updates["github_token"] = ""
        if updates.get("output_dir"):
            path = Path(os.path.expanduser(updates["output_dir"])).resolve()
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError:
                raise UserError(f"Can't use that folder: {path}")
            updates["output_dir"] = str(path)
        save_settings(updates)
        return self.state()

    def check_key(self, body: dict) -> dict:
        provider = body.get("provider", "gemini")
        if provider not in ai.PROVIDERS:
            raise UserError("Unknown AI provider.")
        s = load_settings()
        key = body.get("key") or s["keys"].get(provider, "")
        result = ai.check(provider, key, body.get("ollama_url") or s["ollama_url"])
        return dict(result, default=ai.PROVIDERS[provider]["default_model"])

    # ---------- resumes ----------
    def _output_dir(self) -> Path:
        out = load_settings()["output_dir"]
        if not out:
            raise UserError("Choose where to save your files in Settings first.")
        path = Path(out)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _write_files(self, run: dict) -> None:
        folder = self._output_dir()
        base = safe_filename(" – ".join(x for x in (run["company"], run["role"]) if x)) or "Resume"
        if not run.get("resume_path"):
            run["resume_path"] = str(unique_path(folder, base))
        write_resume(run["profile"], run["resume"], Path(run["resume_path"]))
        if run.get("cover"):
            if not run.get("cover_path"):
                run["cover_path"] = str(unique_path(folder, f"{base} – Cover Letter"))
            write_cover_letter(run["profile"], run["cover"], run["company"], run["role"], Path(run["cover_path"]))

    def _payload(self, run_id: str) -> dict:
        run = self.runs[run_id]
        p = run["profile"]
        return {
            "run": run_id, "company": run["company"], "role": run["role"], "resume": run["resume"],
            "review": run["review"], "changes": run["changes"], "cover": run.get("cover"),
            "history": run["history"],
            "header": {k: p.get(k) for k in ("name", "headline", "email", "phone", "location", "links")},
            "files": {"resume": Path(run["resume_path"]).name,
                      "cover": Path(run["cover_path"]).name if run.get("cover_path") else None},
            "folder": str(Path(run["resume_path"]).parent),
        }

    def generate(self, body: dict) -> dict:
        profile_id = body.get("profile_id", "")
        job_text = (body.get("job_text") or "").strip()
        if not profile_id:
            raise UserError("Create a profile first (Profiles tab).")
        if not job_text:
            raise UserError("Paste the job description first.")
        rec = profiles.load_profile(profile_id)
        self._output_dir()
        client = ai.from_settings(load_settings())

        def task(log):
            result = tailor.generate(client, rec["profile"], job_text, cover=bool(body.get("cover")),
                                     cover_notes=body.get("cover_notes", ""), pages=2 if body.get("two_pages") else 1,
                                     log=log)
            run_id = uuid.uuid4().hex[:12]
            run = dict(result, profile=rec["profile"], profile_id=profile_id, job_text=job_text)
            log("Saving your Word file" + ("s" if result["cover"] else ""))
            self._write_files(run)
            self.runs[run_id] = run
            return self._payload(run_id)

        return {"job": self.start_job(task)}

    def update(self, body: dict) -> dict:
        run = self._run(body)
        facts = [f.strip() for f in body.get("facts", []) if isinstance(f, str) and f.strip()]
        if not facts:
            raise UserError("Type at least one thing you have, then click Update.")
        client = ai.from_settings(load_settings())

        def task(log):
            profile = dict(run["profile"])
            resume, review, changes = tailor.update_with_facts(client, profile, run["job_text"], run["resume"],
                                                               run["review"], facts, run["pages"], log)
            profile["extra_facts"] = profile.get("extra_facts", []) + facts
            run.update(resume=resume, review=review, changes=run["changes"] + changes, profile=profile)
            run["history"].append(review["match_score"])
            if body.get("remember"):
                profiles.add_extra_facts(run["profile_id"], facts)
            log("Saving your Word file")
            self._write_files(run)
            return self._payload(body["run"])

        return {"job": self.start_job(task)}

    def _run(self, body: dict) -> dict:
        run = self.runs.get(body.get("run", ""))
        if not run:
            raise UserError("That resume isn't open anymore. Generate it again.")
        return run

    def open_file(self, body: dict) -> dict:
        run = self._run(body)
        what = body.get("what")
        target = {"resume": run.get("resume_path"), "cover": run.get("cover_path")}.get(what)
        if what == "folder":
            target = str(Path(run["resume_path"]).parent)
        if not target or not Path(target).exists():
            raise UserError("That file isn't there anymore (it may have been moved or deleted).")
        open_path(Path(target))
        return {"ok": True}

    def save_to_github(self, body: dict) -> dict:
        run = self._run(body)
        s = load_settings()
        if not s["github_token"]:
            raise UserError("Add your GitHub token in Settings first (see the README).")
        note = (body.get("note") or "").strip()

        def task(log):
            log("Preparing your files")
            files = {Path(run["resume_path"]).name: Path(run["resume_path"]).read_bytes()}
            if run.get("cover_path"):
                files[Path(run["cover_path"]).name] = Path(run["cover_path"]).read_bytes()
            files["job_description.md"] = run["job_text"].encode("utf-8")
            files["report.md"] = report_markdown(run, note).encode("utf-8")
            title = safe_filename(" – ".join(x for x in (run["company"], run["role"]) if x)) or "Application"
            folder = f"{date.today().isoformat()} {title}"
            message = github_save.commit_message(run["company"], run["role"], run["review"], run["changes"],
                                                 bool(run.get("cover")), note)
            log("Saving to your private GitHub repo")
            url = github_save.save_application(s["github_token"], s["github_repo"], folder, files, message)
            return {"url": url}

        return {"job": self.start_job(task)}


def report_markdown(run: dict, note: str = "") -> str:
    r = run["review"]
    title = " – ".join(x for x in (run["company"], run["role"]) if x) or "Application"
    lines = [f"# {title}", "", f"**Date:** {date.today().isoformat()}  ",
             f"**Match score:** {r['match_score']}/100", ""]
    if note:
        lines += [f"**My note:** {note}", ""]
    if r["strengths"]:
        lines += ["## Why it fits"] + [f"- {x}" for x in r["strengths"]] + [""]
    if r["missing"]:
        lines += ["## What the job asks for that isn't on the resume"]
        lines += [f"- {m['item']} ({m['importance']})" for m in r["missing"]] + [""]
    if run["changes"]:
        lines += ["## What the AI changed"] + [f"- {c}" for c in run["changes"]] + [""]
    return "\n".join(lines)


def make_handler(app: App, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        def _send(self, status: int, body: bytes, ctype: str):
            self.send_response(status)
            self.send_header("Content-Type", ctype if ctype.startswith("image/") else f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: dict):
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json")

        def _allowed(self, api: bool) -> bool:
            if self.headers.get("Host", "") not in allowed_hosts:
                self._json(403, {"error": "Forbidden"})
                return False
            if api and not secrets.compare_digest(self.headers.get("X-App-Key", ""), app.key):
                self._json(403, {"error": "Forbidden"})
                return False
            return True

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in STATIC:
                if not self._allowed(api=False):
                    return
                name, ctype = STATIC[path]
                if ctype.startswith("image/"):
                    return self._send(200, (WEB / name).read_bytes(), ctype)
                text = (WEB / name).read_text(encoding="utf-8")
                if name == "index.html":
                    text = text.replace("{{APP_KEY}}", app.key)
                return self._send(200, text.encode("utf-8"), ctype)
            if not path.startswith("/api/") or not self._allowed(api=True):
                return self._json(404, {"error": "Not found"}) if not path.startswith("/api/") else None
            try:
                if path == "/api/state":
                    return self._json(200, app.state())
                if path.startswith("/api/jobs/"):
                    job = app.jobs.get(path.rsplit("/", 1)[-1])
                    if not job:
                        return self._json(404, {"error": "Unknown job"})
                    return self._json(200, {"status": job["status"], "log": job["log"], "result": job["result"],
                                            "error": job["error"]})
                if path.startswith("/api/profiles/"):
                    return self._json(200, profiles.load_profile(path.rsplit("/", 1)[-1]))
                return self._json(404, {"error": "Not found"})
            except (UserError, ValueError) as e:
                return self._json(400, {"error": str(e)})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if not self._allowed(api=True):
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length > 2_000_000:
                    raise UserError("That's too much text.")
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length else {}
                if not isinstance(body, dict):
                    raise UserError("Bad request.")
                routes = {
                    "/api/settings": app.save_settings,
                    "/api/check-key": app.check_key,
                    "/api/choose-folder": lambda b: {"path": choose_folder()},
                    "/api/profiles/read": lambda b: {"job": app.start_job(lambda log: read_profile(b, log))},
                    "/api/profiles/save": lambda b: {"id": profiles.save_profile(
                        b.get("name", ""), b.get("profile") or {}, b.get("id") or "")},
                    "/api/profiles/delete": lambda b: (profiles.delete_profile(b.get("id", "")), {"ok": True})[1],
                    "/api/generate": app.generate,
                    "/api/update": app.update,
                    "/api/open": app.open_file,
                    "/api/github": app.save_to_github,
                }
                if path not in routes:
                    return self._json(404, {"error": "Not found"})
                return self._json(200, routes[path](body))
            except (UserError, ValueError, ai.AIError, github_save.GitHubError) as e:
                return self._json(400, {"error": str(e)})
            except Exception as e:
                traceback.print_exc()
                return self._json(500, {"error": f"Something went wrong: {e}"})

    return Handler


def read_profile(body: dict, log) -> dict:
    """Pasted text -> profile for the check sheet. 'merge' combines it with an existing profile."""
    text = body.get("text", "")
    if not text.strip():
        raise UserError("Paste your profile text first.")
    log("Reading your profile")
    # The standard format (from our prompt) is read by the app itself: no AI, no limits.
    new = profiles.parse_standard_format(text)
    if new is None:  # some other format (e.g. a pasted resume): let the AI sort it into fields
        new = profiles.parse_profile(ai.from_settings(load_settings()), text)
    if body.get("merge_into"):
        new = profiles.merge_profiles(profiles.load_profile(body["merge_into"])["profile"], new)
    return {"profile": new}


def serve(port: int = 8765):
    """Start on the first free port from `port`. Returns (server, url, app)."""
    app = App()
    last_error = None
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), make_handler(app, p))
            return server, f"http://127.0.0.1:{p}/", app
        except OSError as e:
            last_error = e
    raise OSError(f"No free port found near {port}: {last_error}")
