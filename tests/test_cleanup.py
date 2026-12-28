import pytest
from helpers import seg

from localsubs.cleanup import clean, find_loops


@pytest.mark.parametrize(
    "text", ["Titulky vytvořil JohnyX", "Titulky vytvořil Jirka Kováč", "Titulky vytvořil JohnyX."]
)
def test_credits_are_removed_and_reported(text):
    kept, removed = clean([seg(text), seg("Dobrý den.", 5)], "cs")
    assert [s.text for s in kept] == ["Dobrý den."]
    assert [r.text for r in removed] == [text]


@pytest.mark.parametrize("text", ["Kde jsou ty titulky?", "Ten překlad je špatně."])
def test_talking_about_subtitles_is_kept(text):
    kept, removed = clean([seg(text)], "cs")
    assert len(kept) == 1 and not removed


@pytest.mark.parametrize("text", ["Děkuji.", "Konec."])
def test_doubtful_line_is_kept_with_a_note(text):
    kept, removed = clean([seg(text)], "cs")
    assert kept[0].text == text and kept[0].notes
    assert not removed


def test_word_loop_is_shortened():
    kept, removed = clean([seg("Tak " + "ano, " * 40 + "pojď.")], "cs")
    assert kept[0].text == "Tak ano, pojď."
    assert kept[0].notes and len(removed) == 1


def test_phrase_loop_is_shortened():
    kept, _ = clean([seg("já nevím " * 10)], "cs")
    assert kept[0].text == "já nevím"
    assert kept[0].end == pytest.approx(0.8)


def test_normal_repetition_is_kept():
    kept, removed = clean([seg("Ne, ne, ne, ne!")], "cs")
    assert kept[0].text == "Ne, ne, ne, ne!" and not removed and not kept[0].notes


def test_repeated_segments():
    kept, removed = clean([seg("Pojď sem.", i * 2) for i in range(6)] + [seg("Jdu.", 20)], "cs")
    assert [s.text for s in kept] == ["Pojď sem.", "Jdu."]
    assert len(removed) == 5


def test_uncertain_recognition_is_flagged():
    kept, _ = clean([seg("Co to je?", avg_logprob=-1.4), seg("Nic.", 3, no_speech_prob=0.9)], "cs")
    assert kept[0].notes == ["low confidence"]
    assert kept[1].notes == ["may not be speech"]


def test_music_notes_are_dropped():
    assert clean([seg("♪ ♪")], "cs")[0] == []


def test_find_loops():
    assert find_loops(list("xababab"), 2, 3) == [(1, 2, 3)]
    assert find_loops(list("abc"), 2, 2) == []
