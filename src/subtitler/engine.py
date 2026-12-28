"""Step 2: speech recognition.

The rest of the program only knows the `Engine` interface, so whisper.cpp can be
added later as another class with the same method.
"""

import wave
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .models import Segment, Word


@dataclass
class Transcription:
    language: str
    language_probability: float
    duration: float
    segments: Iterator[Segment]  # the work happens while this is being read


class Engine(Protocol):
    def transcribe(self, wav: Path, language: str | None, vad: bool) -> Transcription:
        """`language=None` means: detect it."""
        ...


class FasterWhisperEngine:
    def __init__(self, model: str):
        # Imported here because it is slow, and `--help` and the tests don't need it.
        from faster_whisper import WhisperModel

        options = {"device": "auto", "compute_type": "auto"}
        try:
            # Otherwise Hugging Face is contacted at every start, even with a cached model.
            self._model = WhisperModel(model, local_files_only=True, **options)
        except Exception:  # not downloaded yet, or only partly
            self._model = WhisperModel(model, **options)

    def transcribe(self, wav: Path, language: str | None, vad: bool) -> Transcription:
        segments, info = self._model.transcribe(
            read_wav(wav),
            language=language,
            vad_filter=vad,
            condition_on_previous_text=False,  # True can cause repetition loops
            word_timestamps=True,
        )
        return Transcription(
            language=info.language,
            language_probability=info.language_probability,
            duration=info.duration,
            segments=(_convert(s) for s in segments),
        )


def read_wav(path: Path):
    """Read our own 16 kHz mono WAV as numbers from -1 to 1.

    Given a file name, faster-whisper would read it with PyAV, and version 1.2.1 fails
    with the newest PyAV.
    """
    import numpy as np

    with wave.open(str(path)) as file:
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2")
    return samples.astype(np.float32) / 32768


def _convert(segment) -> Segment:
    words = [Word(float(w.start), float(w.end), w.word) for w in segment.words or []]
    if not words and segment.text.strip():
        words = [Word(segment.start, segment.end, segment.text)]
    return Segment(
        start=words[0].start if words else segment.start,
        end=words[-1].end if words else segment.end,
        words=words,
        avg_logprob=float(segment.avg_logprob),
        no_speech_prob=float(segment.no_speech_prob),
    )
