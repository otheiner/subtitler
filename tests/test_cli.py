"""The whole pipeline with a pretend engine: needs FFmpeg, but no Whisper model."""

import array
import shutil
import subprocess
import wave

import pytest
from helpers import seg

from localsubs.audio import extract_audio
from localsubs.cli import main
from localsubs.engine import Transcription
from localsubs.errors import UserError

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "Můj film.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=size=64x64:duration=10", "-f", "lavfi", "-i", "sine=duration=10", path)
    return path


class FakeEngine:
    def __init__(self, segments, stop_after=None):
        self.segments, self.stop_after, self.calls = segments, stop_after, []

    def transcribe(self, wav, language, vad):
        with wave.open(str(wav)) as file:
            assert (file.getframerate(), file.getnchannels()) == (16000, 1)
            duration = file.getnframes() / 16000
        self.calls.append((language, vad, duration))

        def work():
            for i, segment in enumerate(self.segments):
                if i == self.stop_after:
                    raise KeyboardInterrupt
                yield segment

        return Transcription(language or "en", 0.5, duration, work())


def start(engine, *args):
    return main([str(a) for a in args], make_engine=lambda model: engine)


def test_writes_srt_next_to_video(video):
    assert start(FakeEngine([seg("Dobrý den.", 1)]), video, "--lang", "cs") == 0
    text = (video.parent / "Můj film.cs.srt").read_text(encoding="utf-8")
    assert text == "1\n00:00:01,000 --> 00:00:02,300\nDobrý den.\n"
    assert not list(video.parent.glob("*.partial.jsonl"))


def test_does_not_replace_existing_file(video):
    existing = video.parent / "Můj film.cs.srt"
    existing.write_text("mine")
    engine = FakeEngine([seg("Dobrý den.")])
    assert start(engine, video, "--lang", "cs") == 1
    assert existing.read_text() == "mine" and not engine.calls
    assert start(engine, video, "--lang", "cs", "--force") == 0
    assert existing.read_text() != "mine"


def test_never_overwrites_the_video(video):
    before = video.read_bytes()
    assert start(FakeEngine([seg("x")]), video, "--lang", "cs", "-o", video, "--force") == 1
    assert video.read_bytes() == before


def test_stop_and_continue(video):
    first = FakeEngine([seg("První věta.", 1), seg("Druhá věta.", 4), seg("Nikdy.", 6)], stop_after=2)
    assert start(first, video, "--lang", "cs") == 130

    second = FakeEngine([seg("Třetí věta.", 1)])  # counted from the point of continuing
    assert start(second, video, "--lang", "cs") == 0
    assert second.calls[0][2] == pytest.approx(10 - 4.8, abs=0.1)
    text = (video.parent / "Můj film.cs.srt").read_text(encoding="utf-8")
    assert "První věta." in text and "Druhá věta." in text
    assert "00:00:05,800 --> 00:00:07,100\nTřetí věta." in text


def test_other_settings_start_from_the_beginning(video):
    start(FakeEngine([seg("Jedna."), seg("Dva.", 3)], stop_after=1), video, "--lang", "cs")
    engine = FakeEngine([seg("One.")])
    start(engine, video, "--lang", "en")
    assert engine.calls[0][2] == pytest.approx(10, abs=0.1)


def test_auto_language_is_shown(video, capsys):
    assert start(FakeEngine([seg("Hello there.")]), video, "--lang", "auto") == 0
    assert "Detected language: en (50% sure)" in capsys.readouterr().err
    assert (video.parent / "Můj film.en.srt").exists()


def test_missing_file_and_missing_track(tmp_path, video):
    assert start(FakeEngine([]), tmp_path / "none.mp4", "--lang", "cs") == 1
    with pytest.raises(UserError, match="no audio track number 2"):
        extract_audio(video, tmp_path / "a.wav", track=2)


def test_late_audio_keeps_its_place(tmp_path):
    """Sound that starts 2 s after the picture must also start at 2 s in the WAV."""
    path, wav = tmp_path / "late.mkv", tmp_path / "late.wav"
    ffmpeg(
        "-f", "lavfi", "-i", "color=size=64x64:duration=5",
        "-itsoffset", "2", "-f", "lavfi", "-i", "sine=duration=3", path,
    )  # fmt: skip
    extract_audio(path, wav)
    with wave.open(str(wav)) as file:
        samples = array.array("h", file.readframes(file.getnframes()))
    first_sound = next(i for i, s in enumerate(samples) if abs(s) > 500) / 16000
    assert first_sound == pytest.approx(2, abs=0.05)
