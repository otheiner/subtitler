"""Read and write the .srt format."""

import re
from pathlib import Path

from .errors import UserError
from .models import Cue


def timestamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def to_srt(cues: list[Cue]) -> str:
    return "\n".join(
        f"{number}\n{timestamp(cue.start)} --> {timestamp(cue.end)}\n{cue.text}\n"
        for number, cue in enumerate(cues, start=1)
    )


def write_srt(cues: list[Cue], path: Path) -> None:
    path.write_text(to_srt(cues), encoding="utf-8", newline="\n")


_TIME = r"(\d+):(\d\d):(\d\d)[,.](\d{3})"
_TIMES = re.compile(rf"\s*{_TIME}\s*-->\s*{_TIME}")


def read_srt(path: Path) -> list[Cue]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise UserError(f"{path.name} is not saved as UTF-8. Convert it first.") from error
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.strip().splitlines()
        for i, line in enumerate(lines[:2]):  # the number above the times may be missing
            if match := _TIMES.match(line):
                h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, match.groups())
                start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
                end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
                if lines[i + 1 :]:
                    cues.append(Cue(start, end, "\n".join(lines[i + 1 :])))
                break
    if not cues:
        raise UserError(f"No subtitles found in {path.name}.")
    return cues
