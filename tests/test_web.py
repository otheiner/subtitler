import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from subtitler import web
from subtitler.cli import parse_args
from subtitler.errors import UserError
from subtitler.models import Cue
from subtitler.srt import write_srt


@pytest.fixture
def server():
    server = web.Server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def call(server, path, data=None, **headers):
    if data is not None:
        headers = {"Content-Type": "application/json", **headers}
        data = json.dumps(data).encode()
    url = f"http://127.0.0.1:{server.server_port}{path}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def wait(server):
    for _ in range(200):
        status = json.loads(call(server, "/api/status")[1])
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("still running")


def test_every_setting_reaches_the_command_line():
    form = {
        "video": ' "/films/-my film.mp4" ', "lang": "cs", "model": "small", "output": "/x/a.srt",
        "audio_track": "2", "no_vad": True, "force": True, "restart": True, "translate": "en",
        "provider": "gemini", "translate_model": "m", "about": "--force is a name",
    }  # fmt: skip
    args = vars(parse_args(web.build_arguments(form)))
    assert args.pop("video") == Path("/films/-my film.mp4")
    assert args.pop("output") == Path("/x/a.srt")
    assert args == {
        "lang": "cs", "model": "small", "audio_track": 2, "no_vad": True, "force": True,
        "restart": True, "translate": "en", "provider": "gemini", "translate_model": "m",
        "about": "--force is a name",
    }  # fmt: skip


def test_page_covers_all_command_line_options():
    names = set(vars(parse_args(["x", "--lang", "cs"])))
    assert names == {"video"} | set(web.TEXT_OPTIONS) | set(web.SWITCHES)
    page = web.PAGE.read_text(encoding="utf-8")
    assert all(f'name="{name}"' in page for name in names)


def test_empty_settings_are_left_out():
    arguments = web.build_arguments({"video": "a.mp4", "lang": "cs", "output": "", "provider": "gemini"})
    assert arguments == ["--lang=cs", "--", "a.mp4"]
    with pytest.raises(UserError):
        web.build_arguments({"video": "a.mp4"})
    with pytest.raises(UserError):
        web.build_arguments({"lang": "cs"})


def test_other_websites_are_refused(server):
    assert call(server, "/")[0] == 200
    assert call(server, "/api/options", Host="evil.example")[0] == 403
    assert call(server, "/api/start", {}, **{"Content-Type": "text/plain"})[0] == 415


def test_key_is_never_sent_to_the_page(server, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET")
    body = call(server, "/api/options")[1]
    assert b"SECRET" not in body
    gemini = next(p for p in json.loads(body)["providers"] if p["name"] == "gemini")
    assert gemini["has_key"] is True


def test_second_start_finds_the_running_page(server):
    assert web.already_running(server.server_port)
    server_without_page = web.Server(0)
    port = server_without_page.server_port
    server_without_page.server_close()
    assert not web.already_running(port)


def test_list_folder(tmp_path):
    (tmp_path / "Filmy").mkdir()
    for name in ["b.MP4", "a.srt", "notes.txt", ".hidden.mp4"]:
        (tmp_path / name).touch()
    result = web.list_folder(str(tmp_path / "b.MP4"))  # a file opens its folder
    assert [f["name"] for f in result["folders"]] == ["Filmy"]
    assert [f["name"] for f in result["files"]] == ["a.srt", "b.MP4"]


def test_failed_job_shows_the_reason(server, tmp_path):
    code, _ = call(server, "/api/start", {"video": str(tmp_path / "none.mp4"), "lang": "cs"})
    assert code == 200
    status = wait(server)
    assert status["state"] == "failed" and "File not found" in status["log"]
    assert call(server, "/api/download?number=0")[0] == 400


def test_translation_job_from_start_to_download(server, tmp_path, monkeypatch):
    """A real run of the program, with a pretend translation service."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Service(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": "1| Good day."}}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    service = HTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    monkeypatch.setenv("CUSTOM_BASE_URL", f"http://127.0.0.1:{service.server_port}")
    source = tmp_path / "Můj film.cs.srt"
    write_srt([Cue(1, 2.5, "Dobrý den.")], source)
    form = {"video": str(source), "lang": "cs", "translate": "en", "provider": "custom", "translate_model": "m"}
    call(server, "/api/start", form)
    status = wait(server)
    service.shutdown()
    service.server_close()
    assert status["state"] == "done", status["log"]
    path = str((tmp_path / "Můj film.en.srt").resolve())
    assert status["saved"] == [{"label": "Translation (en)", "path": path}]
    assert status["progress"] == 1 and "@" not in status["log"]
    assert b"Good day." in call(server, "/api/download?number=0")[1]
