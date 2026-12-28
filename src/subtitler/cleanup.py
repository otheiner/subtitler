"""Step 3: deal with text that Whisper invented.

Only two things are removed: subtitle credits, and the extra copies in a repetition
loop. Everything removed is returned to the caller so that it can be shown.
Lines that are merely suspicious stay in, with a note.
"""

import re
from dataclasses import dataclass, replace

from .models import Segment, Word

# Credits learned from subtitle files. Nobody says these in a film. The whole line
# must match. "*" applies to every language, because Whisper also mixes them up.
CREDITS = {
    "*": [
        r".*\bamara\.org\b.*",
        r".*\bwww\.\S+\.\w+\b.*",
    ],
    "cs": [
        r"(titulky|překlad)( a (titulky|překlad|korekce|časování))? (vytvořila?|přeložila?|připravila?)\b.*",
        r"titulky:? johnyx\b.*",
    ],
    "en": [r"(subtitles|captions|subtitled|captioned|translated) by\b.*"],
}

# Often invented over music or silence, but also real dialogue: flagged, never removed.
DOUBTFUL = {
    "cs": {"konec", "děkuji", "děkuju", "děkuji za pozornost", "děkujeme za pozornost"},
    "en": {"the end", "thank you", "thanks for watching", "thank you for watching", "you", "bye"},
}

# How often something must repeat, back to back, to count as a loop.
WORD_LOOP = 6  # "Ne, ne, ne, ne!" is normal speech
SEGMENT_LOOP = 4


@dataclass
class Removed:
    start: float
    text: str
    reason: str


def clean(segments: list[Segment], language: str) -> tuple[list[Segment], list[Removed]]:
    removed: list[Removed] = []
    kept: list[Segment] = []

    for segment in segments:
        text = segment.text
        if not normalise(text):
            continue  # only punctuation or music notes
        if _is_credit(text, language):
            removed.append(Removed(segment.start, text, "subtitle credit"))
            continue
        kept.append(_collapse_words(segment, removed))

    kept = _collapse_segments(kept, removed)
    for segment in kept:
        _flag(segment, language)
    return kept, sorted(removed, key=lambda r: r.start)


def normalise(text: str) -> str:
    """Lower case, without punctuation, so that "Děkuji." equals "děkuji"."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def find_loops(keys: list[str], max_period: int, min_repeats: int) -> list[tuple[int, int, int]]:
    """Find back-to-back repeats, as (start, period, repeats).

    ["a", "b", "a", "b", "a", "b"] contains a loop with period 2 and 3 repeats.
    """
    loops = []
    i = 0
    while i < len(keys):
        for period in range(1, max_period + 1):
            pattern = keys[i : i + period]
            repeats = 1
            while keys[i + repeats * period : i + (repeats + 1) * period] == pattern:
                repeats += 1
            if repeats >= min_repeats:
                loops.append((i, period, repeats))
                i += period * repeats
                break
        else:
            i += 1
    return loops


def _collapse_words(segment: Segment, removed: list[Removed]) -> Segment:
    loops = find_loops([normalise(w.text) for w in segment.words], 8, WORD_LOOP)
    if not loops:
        return segment
    words: list[Word] = []
    position = 0
    for start, period, repeats in loops:
        words += segment.words[position : start + period]
        position = start + period * repeats
        phrase = "".join(w.text for w in segment.words[start : start + period]).strip()
        extra_start = segment.words[start + period].start
        removed.append(Removed(extra_start, phrase, f"repeated {repeats} times, kept once"))
    words += segment.words[position:]
    return replace(
        segment,
        start=words[0].start,
        end=words[-1].end,
        words=words,
        notes=segment.notes + ["repetition loop shortened"],
    )


def _collapse_segments(segments: list[Segment], removed: list[Removed]) -> list[Segment]:
    kept: list[Segment] = []
    position = 0
    for start, period, repeats in find_loops([normalise(s.text) for s in segments], 3, SEGMENT_LOOP):
        kept += segments[position : start + period]
        for segment in kept[-period:]:
            segment.notes.append("repetition loop shortened")
        position = start + period * repeats
        for segment in segments[start + period : position]:
            removed.append(Removed(segment.start, segment.text, "repeated line"))
    return kept + segments[position:]


def _is_credit(text: str, language: str) -> bool:
    line = " ".join(text.lower().split())
    return any(re.fullmatch(p, line) for p in CREDITS["*"] + CREDITS.get(language, []))


def _flag(segment: Segment, language: str) -> None:
    if normalise(segment.text) in DOUBTFUL.get(language, set()):
        segment.notes.append("often invented by Whisper")
    if segment.no_speech_prob > 0.6:
        segment.notes.append("may not be speech")
    if segment.avg_logprob < -1.0:
        segment.notes.append("low confidence")
