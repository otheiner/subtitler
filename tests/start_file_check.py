"""Run the start file of this system and use the page like a person would.

GitHub runs this on Mac, Windows and Linux. It downloads the smallest Whisper model:
    python tests/start_file_check.py
"""

import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
API = "http://127.0.0.1:8765/api/"
START = {
    "win32": ["cmd", "/c", str(PROJECT / "start-windows.bat")],
    "darwin": [str(PROJECT / "start-mac.command")],
}.get(sys.platform, [str(PROJECT / "start-linux.sh")])


def call(path, data=None):
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request(API + path, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def wait_until(ready, seconds, what, page=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if page and page.poll() is not None:
            break  # the start file gave up
        try:
            if result := ready():
                return result
        except OSError:
            pass  # the page is not there yet
        time.sleep(0.2)
    raise SystemExit(f"Waited too long for: {what}")


def finished():
    status = call("status")
    return status if status["state"] != "running" else None


def make_video(path, seconds):
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y",
         "-f", "lavfi", "-i", f"color=size=64x64:rate=5:duration={seconds}",
         "-f", "lavfi", "-i", f"anoisesrc=amplitude=0.1:duration={seconds}", str(path)],
        check=True,
    )  # fmt: skip


def main():
    folder = Path(tempfile.mkdtemp())
    short, long = folder / "Můj krátký film.mp4", folder / "long.mp4"
    make_video(short, 5)
    make_video(long, 1800)

    page = subprocess.Popen(START, cwd=folder, stdin=subprocess.DEVNULL, env={**os.environ, "BROWSER": "true"})
    try:
        wait_until(lambda: call("status")["app"] == "subtitler", 400, "the page", page)
        print("The page is open.")

        call("start", {"video": str(short), "lang": "cs", "model": "tiny"})
        status = wait_until(finished, 300, "the transcription")
        assert status["state"] == "done", status["log"]
        assert short.with_name("Můj krátký film.cs.srt").exists()
        print("Transcription works.")

        call("start", {"video": str(long), "lang": "cs", "model": "tiny", "no_vad": True})
        wait_until(lambda: "Listening" in call("status")["log"], 120, "the second job")
        call("stop", {})
        status = wait_until(finished, 120, "the job to stop")
        assert status["state"] == "stopped", status
        assert "Finished work is kept" in status["log"], status["log"]
        assert not glob.glob(os.path.join(tempfile.gettempdir(), "subtitler-*")), "temporary audio was left"
        print("Stop works.")
    finally:
        if sys.platform == "win32":  # the start file, and the program it started
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(page.pid)], capture_output=True)
        else:
            page.terminate()


if __name__ == "__main__":
    main()
