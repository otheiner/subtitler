"""Save recognised segments while working, so a cancelled film can be resumed.

The file has one JSON object per line: first the settings, then the segments.
"""

import json
from dataclasses import asdict
from pathlib import Path

from .models import Segment, Word


class Checkpoint:
    def __init__(self, path: Path, settings: dict):
        self.path = path
        self.settings = settings  # a checkpoint made with other settings is not used
        self.language: str | None = None
        self.segments: list[Segment] = []

    def load(self) -> bool:
        """Read earlier work. Returns False if there is nothing usable."""
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
            header = json.loads(lines[0])
            if header["settings"] != self.settings:
                return False
            segments = []
            for line in lines[1:]:
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    break  # the program was stopped in the middle of this line
                data["words"] = [Word(**w) for w in data["words"]]
                segments.append(Segment(**data))
        except (OSError, ValueError, IndexError, KeyError, TypeError):
            return False
        self.language, self.segments = header["language"], segments
        return bool(segments)

    def start(self, language: str) -> None:
        self.language = language
        header = {"settings": self.settings, "language": language}
        lines = [header] + [asdict(s) for s in self.segments]
        self.path.write_text("".join(_line(x) for x in lines), encoding="utf-8")

    def add(self, segment: Segment) -> None:
        self.segments.append(segment)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(_line(asdict(segment)))

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def _line(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False) + "\n"
