"""The local web page.

It only collects settings: each job runs the command-line program as a separate process.
So both always behave the same, and stopping a job is the same as pressing Ctrl+C.
"""

import http.client
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .cli import FOR_WEB_PAGE
from .errors import UserError
from .providers import PRESETS, load_settings
from .translate import LANGUAGES

PORT = 8765
PAGE = Path(__file__).with_name("page.html")
MODELS = ["large-v3-turbo", "large-v3", "medium", "small", "base", "tiny"]
FILE_TYPES = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".mpg", ".mpeg", ".ts", ".m2ts", ".wmv",
    ".flv", ".ogv", ".mp3", ".m4a", ".wav", ".flac", ".ogg", ".srt",
}  # fmt: skip

# Setting on the page -> option of the command line
TEXT_OPTIONS = {
    "lang": "--lang",
    "model": "--model",
    "output": "--output",
    "audio_track": "--audio-track",
    "translate": "--translate",
    "provider": "--provider",
    "translate_model": "--translate-model",
    "about": "--about",
}
SWITCHES = {"no_vad": "--no-vad", "force": "--force", "restart": "--restart"}


def build_arguments(form: dict) -> list[str]:
    video = _clean_path(form.get("video"))
    if not video:
        raise UserError("Choose a file first.")
    if not form.get("lang"):
        raise UserError("Choose the language spoken in the film.")
    form = {**form, "output": _clean_path(form.get("output"))}
    if not form.get("translate"):
        form = {k: v for k, v in form.items() if k not in ("provider", "translate_model", "about")}

    arguments = []
    for name, option in TEXT_OPTIONS.items():
        value = str(form.get(name) or "").strip()
        if value:
            arguments.append(f"{option}={value}")  # "=" so that a value can start with "-"
    arguments += [option for name, option in SWITCHES.items() if form.get(name)]
    return arguments + ["--", video]


def _clean_path(value) -> str:
    """Accept paths as people paste them: in quotes, or starting with ~."""
    path = str(value or "").strip()
    if len(path) > 1 and path[0] == path[-1] and path[0] in "\"'":
        path = path[1:-1]
    return os.path.expanduser(path)


class Job:
    """One run of the command-line program."""

    def __init__(self, arguments: list[str]):
        self.log = "$ " + shlex.join(["subtitler", *arguments]) + "\n\n"
        self.step = "Starting..."
        self.progress: float | None = None
        self.saved: list[tuple[str, Path]] = []  # what it is, and where
        self.stopping = False
        self.process = subprocess.Popen(
            [sys.executable, "-m", "subtitler", *arguments],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            # Windows can only send "stop" to a process that has its own group.
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
            env={**os.environ, FOR_WEB_PAGE: "1", "PYTHONIOENCODING": "utf-8"},
        )
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in self.process.stderr:
            if not line.startswith("@"):
                self.log += line
                if line.rstrip().endswith("..."):
                    self.step, self.progress = line.strip(), None
                continue
            data = json.loads(line[1:])
            if "saved" in data:
                self.saved.append((data["label"], Path(data["saved"])))
            else:
                self.step, self.progress = data["step"], data["progress"]
        self.process.wait()

    @property
    def running(self) -> bool:
        return self._reader.is_alive()

    def stop(self) -> None:
        self.stopping = True
        if self.process.poll() is None:
            if os.name == "nt":
                self.process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.process.send_signal(signal.SIGINT)

    def status(self) -> dict:
        if self.running:
            state = "running"
        elif self.process.returncode == 0:
            state = "done"
        else:
            state = "stopped" if self.stopping else "failed"
        return {
            "state": state,
            "step": "Stopping..." if self.stopping else self.step,
            "progress": self.progress,
            "log": self.log,
            "saved": [{"label": label, "path": str(path)} for label, path in self.saved],
        }


def options() -> dict:
    """What the page needs to fill its menus. Says whether a key exists, never the key."""
    settings = load_settings()
    return {
        "languages": sorted(LANGUAGES.items(), key=lambda item: item[1]),
        "models": MODELS,
        "provider": (settings.get("TRANSLATE_PROVIDER") or "ollama").lower(),
        "translate_model": settings.get("TRANSLATE_MODEL", ""),
        "providers": [
            {
                "name": p.name,
                "model": p.model,
                "key_name": p.key_name,
                "has_key": bool(settings.get(p.key_name)),
            }
            for p in PRESETS.values()
        ],
        "env_file": str(Path.cwd() / ".env"),
    }


def list_folder(folder: str) -> dict:
    path = Path(_clean_path(folder) or Path.cwd()).resolve()
    if not path.is_dir():
        path = path.parent if path.parent.is_dir() else Path.cwd()
    folders, files = [], []
    for entry in sorted(path.iterdir(), key=lambda e: e.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            folders.append(entry.name)
        elif entry.suffix.lower() in FILE_TYPES:
            files.append(entry.name)
    return {
        "folder": str(path),
        "parent": str(path.parent),
        "folders": [{"name": n, "path": str(path / n)} for n in folders],
        "files": [{"name": n, "path": str(path / n)} for n in files],
    }


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)  # not reachable from other computers
        self.job: Job | None = None
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server: Server

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_POST(self) -> None:
        self._answer(self._post)

    def _answer(self, action) -> None:
        # Other websites open in the same browser must not be able to use this server.
        # Checking Host stops them from reading answers under a name of their own.
        port = self.server.server_port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self._send(403, {"error": "Wrong address."})
        try:
            action()
        except (UserError, OSError, ValueError) as error:
            self._send(400, {"error": str(error)})

    def _get(self) -> None:
        url = urlsplit(self.path)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        job = self.server.job
        if url.path == "/":
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/options":
            self._send(200, options())
        elif url.path == "/api/files":
            self._send(200, list_folder(query.get("folder", "")))
        elif url.path == "/api/status":
            self._send(200, {"app": "subtitler", **(job.status() if job else {"state": "none"})})
        elif url.path == "/api/download":
            number = int(query.get("number", ""))
            if not job or not 0 <= number < len(job.saved):  # only files this job wrote
                raise UserError("There is no such file.")
            _, path = job.saved[number]
            self._send(200, path.read_bytes(), "application/x-subrip", path.name)
        else:
            self._send(404, {"error": "Not found."})

    def _post(self) -> None:
        # Browsers don't let other websites send this type without asking us first.
        if self.headers.get("Content-Type") != "application/json":
            return self._send(415, {"error": "Expected JSON."})
        form = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if not isinstance(form, dict):
            raise UserError("Expected a JSON object.")
        with self.server.lock:
            job = self.server.job
            if self.path == "/api/start":
                if job and job.running:
                    raise UserError("Another film is being processed. Stop it first.")
                self.server.job = job = Job(build_arguments(form))
            elif self.path == "/api/stop" and job:
                job.stop()
            else:
                return self._send(404, {"error": "Not found."})
        self._send(200, job.status())

    def _send(self, code: int, body, kind: str = "application/json", filename: str = "") -> None:
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if filename:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename)}")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass  # no line in the terminal for every request


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as response:
            return json.load(response).get("app") == "subtitler"
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False


def serve(open_browser: bool = True) -> int:
    try:
        server = Server(PORT)
    except OSError:
        if already_running(PORT):
            print("Subtitler is already running. Opening its page.")
            if open_browser:
                webbrowser.open(f"http://127.0.0.1:{PORT}")
            return 0
        server = Server(0)  # another program uses the port: take any free one
    if hasattr(signal, "SIGHUP"):  # closing the terminal window is the same as Ctrl+C
        signal.signal(signal.SIGHUP, signal.default_int_handler)
    address = f"http://127.0.0.1:{server.server_port}"
    print(f"Subtitler is running at {address}\nPress Ctrl+C to quit.", flush=True)
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye.")
    finally:
        if server.job and server.job.running:
            server.job.stop()
        server.server_close()
    return 0
