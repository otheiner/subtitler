import pytest

from localsubs.models import Cue
from localsubs.srt import timestamp, to_srt, write_srt


@pytest.mark.parametrize(
    "seconds, expected",
    [
        (0, "00:00:00,000"),
        (1.5, "00:00:01,500"),
        (59.9996, "00:01:00,000"),  # rounding must carry over
        (3661.042, "01:01:01,042"),
        (-0.01, "00:00:00,000"),
    ],
)
def test_timestamp(seconds, expected):
    assert timestamp(seconds) == expected


def test_srt_layout():
    cues = [Cue(0, 1.5, "Ahoj."), Cue(2, 4, "Jak se\nmáš?")]
    assert to_srt(cues) == (
        "1\n00:00:00,000 --> 00:00:01,500\nAhoj.\n\n"
        "2\n00:00:02,000 --> 00:00:04,000\nJak se\nmáš?\n"
    )


def test_file_is_utf8(tmp_path):
    path = tmp_path / "a.srt"
    write_srt([Cue(0, 1, "Příliš žluťoučký kůň")], path)
    assert "Příliš žluťoučký kůň" in path.read_bytes().decode("utf-8")
