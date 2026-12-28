import random

import pytest
from helpers import seg

from subtitler.formatting import GAP, MAX_DURATION, MAX_LINE, make_cues
from subtitler.models import Segment, Word

LONG = (
    "Když jsem byl malý, chodili jsme s dědou každou neděli k řece, a on mi vždycky "
    "vyprávěl o válce. Nikdy jsem mu nevěřil, ale dneska vím, že to všechno byla pravda."
)


def flat(cues):
    return " ".join(c.text.replace("\n", " ") for c in cues)


def test_short_line_stays_whole_and_is_long_enough():
    (cue,) = make_cues([seg("Ahoj.", 10)])
    assert (cue.start, cue.text) == (10, "Ahoj.")
    assert cue.end == pytest.approx(11.3)


def test_long_segment_is_split_without_losing_words():
    cues = make_cues([seg(LONG)])
    assert flat(cues) == LONG
    assert len(cues) > 1
    assert any(c.text.endswith("válce.") for c in cues)  # split at the sentence


def test_line_does_not_end_with_single_letter_word():
    (cue,) = make_cues([seg("Potkali jsme se tenkrát náhodou v kavárně na rohu", per_word=0.3)])
    assert "\n" in cue.text and not cue.text.split("\n")[0].endswith(" v")


def test_pause_starts_a_new_cue_at_the_right_time():
    a, b = seg("Počkej."), seg("Už jdu.", 4)
    cues = make_cues([Segment(0, b.end, a.words + b.words)])
    assert [c.start for c in cues] == [0, 4]


def test_flashing_cues_are_joined():
    cues = make_cues([seg("Hej!"), seg("Stůj!", 0.5)])
    assert [c.text for c in cues] == ["Hej! Stůj!"]


def test_too_fast_is_flagged():
    cues = make_cues([seg(LONG, per_word=0.1)])
    assert any("too fast to read" in c.notes for c in cues)


def test_hyphenated_word_is_not_split():
    words = [Word(i * 0.2, i * 0.2 + 0.2, t) for i, t in enumerate([" slovo"] * 6 + [" e", "-mail"] + [" slovo"] * 3)]
    assert "e-mail" in make_cues([Segment(0, 3, words)])[0].text


def test_language_without_spaces():
    words = [Word(i * 0.2, i * 0.2 + 0.2, "字") for i in range(120)]
    cues = make_cues([Segment(0, 24, words)])
    assert "".join(c.text.replace("\n", "") for c in cues) == "字" * 120


def test_no_segments():
    assert make_cues([]) == []


def test_rules_hold_for_random_speech():
    rng = random.Random(1)
    for _ in range(200):
        segments, time = [], 0.0
        for _ in range(15):
            time += rng.choice([0, 0, 0.2, 3])
            text = " ".join("a" * rng.randint(1, 12) + rng.choice(["", "", ",", "."]) for _ in range(rng.randint(1, 40)))
            segments.append(seg(text, time, rng.uniform(0.02, 0.9)))
            time = segments[-1].end
        cues = make_cues(segments)
        assert flat(cues) == " ".join(s.text for s in segments)
        for cue in cues:
            lines = cue.text.split("\n")
            assert len(lines) <= 2 and all(len(line) <= MAX_LINE for line in lines)
            assert 0 < cue.end - cue.start <= MAX_DURATION + 0.001
        for a, b in zip(cues, cues[1:]):
            assert b.start - a.end >= GAP - 0.001
