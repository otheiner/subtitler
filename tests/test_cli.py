"""The whole pipeline with a pretend engine: needs FFmpeg, but no Whisper model."""

import array
import shutil
import signal
import subprocess
import wave

import pytest
from helpers import seg

from subtitler import cli, translate
from subtitler.audio import extract_audio
from subtitler.cli import main
from subtitler.engine import Transcription, read_wav
from subtitler.errors import UserError
from subtitler.providers import Provider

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


@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
def test_stop_is_not_lost_while_an_object_is_deleted(video):
    class StopsWhenDeleted:
        def __del__(self):
            signal.raise_signal(signal.SIGINT)  # Python ignores the exception from this

    class Engine(FakeEngine):
        def transcribe(self, *args, **options):
            StopsWhenDeleted()
            return super().transcribe(*args, **options)

    before = signal.getsignal(signal.SIGINT)
    try:
        assert start(Engine([seg("Jedna."), seg("Dva.", 3)]), video, "--lang", "cs") == 130
    finally:
        signal.signal(signal.SIGINT, before)


def test_other_settings_start_from_the_beginning(video):
    start(FakeEngine([seg("Jedna."), seg("Dva.", 3)], stop_after=1), video, "--lang", "cs")
    engine = FakeEngine([seg("One.")])
    start(engine, video, "--lang", "en")
    assert engine.calls[0][2] == pytest.approx(10, abs=0.1)


def test_auto_language_is_shown(video, capsys):
    assert start(FakeEngine([seg("Hello there.")]), video, "--lang", "auto") == 0
    assert "Detected language: en (50% sure)" in capsys.readouterr().err
    assert (video.parent / "Můj film.en.srt").exists()


def test_detected_language_equal_to_target_keeps_both_files(video, monkeypatch):
    monkeypatch.setattr(cli, "choose_provider", lambda *a: Provider("test", "", "m", reads_whole_film=False))
    monkeypatch.setattr(translate, "ask", lambda *a: "1| Hello, there.")
    assert start(FakeEngine([seg("Hello their.")]), video, "--lang", "auto", "--translate", "en") == 0
    assert "Hello their." in (video.parent / "Můj film.transcription.en.srt").read_text(encoding="utf-8")
    assert "Hello, there." in (video.parent / "Můj film.corrected.en.srt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "arguments, result, transcription",
    [
        ("film.mp4 --lang cs", None, "film.cs.srt"),
        ("film.mp4 --lang cs -o my.srt", None, "my.srt"),
        ("film.mp4 --lang cs --translate fr", "film.fr.srt", "film.transcription.cs.srt"),
        ("film.mp4 --lang cs --translate cs", "film.corrected.cs.srt", "film.transcription.cs.srt"),
        ("film.mp4 --lang cs --translate fr -o my.srt", "my.srt", "my.transcription.cs.srt"),
        ("film.mp4 --lang cs --translate fr -o my.fr.srt", "my.fr.srt", "my.transcription.cs.srt"),
        ("film.cs.srt --lang cs --translate fr", "film.fr.srt", None),
        ("film.transcription.cs.srt --lang cs --translate fr", "film.fr.srt", None),
        ("film.transcription.cs.srt --lang cs --translate cs", "film.corrected.cs.srt", None),
    ],
)
def test_file_names(arguments, result, transcription):
    args = cli.parse_args(arguments.split())
    if result:
        assert cli.translation_path(args, "cs").name == result
    if transcription:
        assert cli.transcription_path(args, "cs").name == transcription


def test_missing_file_and_missing_track(tmp_path, video):
    assert start(FakeEngine([]), tmp_path / "none.mp4", "--lang", "cs") == 1
    with pytest.raises(UserError, match="no audio track number 2"):
        extract_audio(video, tmp_path / "a.wav", track=2)


def test_read_wav(tmp_path):
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(array.array("h", [0, 16384, -32768]).tobytes())
    assert read_wav(path).tolist() == [0, 0.5, -1]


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
