"""Step 4: turn recognised speech into comfortable subtitles.

All layout works on words, because each word carries its own time. When a long
segment is split, the new cues therefore start exactly when the words are spoken.
"""

from dataclasses import dataclass

from .models import Cue, Segment, Word, join_words

MAX_LINE = 42  # characters
MIN_DURATION = 1.3  # seconds
MAX_DURATION = 6.5
GAP = 0.08  # between two cues, about two film frames
LONG_PAUSE = 1.5  # silence inside a segment that always starts a new cue
COMFORTABLE_CPS = 17  # stay on screen long enough for this, if there is room
MAX_CPS = 25  # faster than this gets flagged

SENTENCE_END = (".", "!", "?", "…", "。", "！", "？")
CLAUSE_END = (",", ";", ":", "–", "—", "、", "，")


@dataclass
class _Block:
    """The words of a future cue."""

    words: list[Word]
    notes: list[str]

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end


def make_cues(segments: list[Segment]) -> list[Cue]:
    blocks = [
        _Block(words, list(segment.notes))
        for segment in segments
        if segment.words
        for words in _split(segment.words)
    ]
    blocks.sort(key=lambda b: b.start)
    cues = [Cue(b.start, b.end, wrap(b.words), b.notes) for b in _merge_short(blocks)]
    _set_times(cues)
    for cue in cues:
        if reading_speed(cue) > MAX_CPS:
            cue.notes.append("too fast to read")
    return cues


def reading_speed(cue: Cue) -> float:
    """Characters per second."""
    return len(cue.text.replace("\n", " ")) / max(cue.end - cue.start, 0.001)


def wrap(words: list[Word]) -> str:
    """One line if it fits, otherwise two, broken at a natural place."""
    text = join_words(words)
    if len(text) <= MAX_LINE:
        return text
    options = []
    for i in _break_points(words):
        top, bottom = join_words(words[:i]), join_words(words[i:])
        if len(top) <= MAX_LINE and len(bottom) <= MAX_LINE:
            cost = abs(len(top) - len(bottom)) - 20 * _break_quality(words, i)
            options.append((cost, f"{top}\n{bottom}"))
    return min(options)[1] if options else text


def wrap_text(text: str) -> str:
    """Wrap text that has no word times, such as a translation. Always at most two lines."""
    words = [Word(0, 0, f" {w}") for w in text.split()]
    wrapped = wrap(words)
    if len(wrapped) <= MAX_LINE or "\n" in wrapped or len(words) < 2:
        return wrapped
    # Too long for two normal lines: break near the middle rather than lose text.
    cut = min(range(1, len(words)), key=lambda i: abs(len(wrapped) - 2 * len(join_words(words[:i]))))
    return f"{join_words(words[:cut])}\n{join_words(words[cut:])}"


def _break_points(words: list[Word]) -> list[int]:
    """Where a line may end. Never inside "e-mail", which can come as two words.

    Languages written without spaces have no such marks, so any word will do.
    """
    spaced = [i for i in range(1, len(words)) if words[i].text.startswith(" ")]
    return spaced or list(range(1, len(words)))


def _break_quality(words: list[Word], i: int) -> float:
    """How natural it is to break before word i: 1 is best, below 0 is bad."""
    before = words[i - 1].text.strip()
    if before.endswith(SENTENCE_END):
        return 1.0
    if before.endswith(CLAUSE_END):
        return 0.6
    if len(before) == 1:
        return -0.5  # don't leave "v", "s", "k" or "a" at the end of a line
    return 0.0


def _fits(words: list[Word]) -> bool:
    text = join_words(words)
    one_or_two_lines = len(text) <= MAX_LINE or "\n" in wrap(words)
    return one_or_two_lines and words[-1].end - words[0].start <= MAX_DURATION


def _split(words: list[Word]) -> list[list[Word]]:
    """Cut in two at the best place, and repeat until every part fits."""
    if len(words) == 1:
        return [words]
    pauses = {i: words[i].start - words[i - 1].end for i in _break_points(words)}
    longest = max(pauses, key=pauses.get)
    if pauses[longest] >= LONG_PAUSE:
        cut = longest
    elif _fits(words):
        return [words]
    else:
        total = len(join_words(words))

        def cost(i: int) -> float:
            left = len(join_words(words[:i]))
            imbalance = abs(total - 2 * left) / total
            return imbalance - 0.5 * _break_quality(words, i) - min(max(pauses[i], 0), 1.0)

        cut = min(pauses, key=cost)
    return _split(words[:cut]) + _split(words[cut:])


def _merge_short(blocks: list[_Block]) -> list[_Block]:
    """Join a cue that would flash by with the one right after it, if both fit."""
    merged: list[_Block] = []
    for block in blocks:
        if merged:
            previous = merged[-1]
            no_time = block.start - previous.start < MIN_DURATION
            joined = previous.words + block.words
            if no_time and block.start - previous.end < 0.5 and _fits(joined):
                notes = list(dict.fromkeys(previous.notes + block.notes))
                merged[-1] = _Block(joined, notes)
                continue
        merged.append(block)
    return merged


def _set_times(cues: list[Cue]) -> None:
    """Apply the shortest and longest duration, and keep a gap before the next cue."""
    for previous, cue in zip(cues, cues[1:]):
        cue.start = max(cue.start, previous.start + 2 * GAP)
    for i, cue in enumerate(cues):
        reading_time = len(cue.text) / COMFORTABLE_CPS
        wanted = max(cue.end - cue.start, MIN_DURATION, reading_time)
        cue.end = cue.start + min(wanted, MAX_DURATION)
        if i + 1 < len(cues):
            cue.end = min(cue.end, cues[i + 1].start - GAP)
