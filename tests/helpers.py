from localsubs.models import Segment, Word


def seg(text, start=0.0, per_word=0.4, **extra):
    """A segment whose words follow each other without pauses."""
    words = [
        Word(start + i * per_word, start + (i + 1) * per_word, " " + w)
        for i, w in enumerate(text.split())
    ]
    return Segment(words[0].start, words[-1].end, words, **extra)
