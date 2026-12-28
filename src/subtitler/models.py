"""The small data types that the pipeline steps pass to each other."""

from dataclasses import dataclass, field


@dataclass
class Word:
    start: float
    end: float
    text: str  # as Whisper gives it: a leading space means "new word"


@dataclass
class Segment:
    """A piece of recognised speech, before it is laid out as subtitles."""

    start: float
    end: float
    words: list[Word]
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0
    notes: list[str] = field(default_factory=list)  # why a person should check it

    @property
    def text(self) -> str:
        return join_words(self.words)


@dataclass
class Cue:
    """One subtitle as it appears on screen. Text may contain one line break."""

    start: float
    end: float
    text: str
    notes: list[str] = field(default_factory=list)


def join_words(words: list[Word]) -> str:
    return "".join(w.text for w in words).strip()
