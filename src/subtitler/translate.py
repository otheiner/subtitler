"""Step 5: translate finished subtitles, or correct them in their own language.

The model only sees numbered lines of text. Timings never leave our code, so it
cannot get them wrong.
"""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from .cleanup import normalise
from .errors import UserError
from .formatting import MAX_CPS, reading_speed, wrap_text
from .models import Cue
from .providers import Provider, ask

CONTEXT = 8  # earlier subtitles shown with each batch
TRIES = 3  # for lines that did not come back

LANGUAGES = {
    "cs": "Czech", "sk": "Slovak", "en": "English", "de": "German", "fr": "French",
    "es": "Spanish", "it": "Italian", "pl": "Polish", "pt": "Portuguese", "nl": "Dutch",
    "uk": "Ukrainian", "ru": "Russian", "hu": "Hungarian", "sv": "Swedish", "da": "Danish",
    "no": "Norwegian", "fi": "Finnish", "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "ar": "Arabic", "bg": "Bulgarian", "ca": "Catalan", "hr": "Croatian", "et": "Estonian",
    "el": "Greek", "he": "Hebrew", "hi": "Hindi", "id": "Indonesian", "is": "Icelandic",
    "lv": "Latvian", "lt": "Lithuanian", "fa": "Persian", "ro": "Romanian", "sr": "Serbian",
    "sl": "Slovenian", "th": "Thai", "tr": "Turkish", "vi": "Vietnamese",
}  # fmt: skip

SYSTEM = """You translate film subtitles from {source} to {target}.
The {source} text comes from automatic speech recognition and contains mistakes. When the context \
makes clear what was really said, translate that.
Rules:
- Each input line is NUMBER| TEXT. Answer with exactly one line NUMBER| TRANSLATION for each.
- Keep the numbers. Never merge, split, skip or add lines, even if a sentence continues on the next line.
- Write natural, short spoken {target}. Keep the tone, including slang and swearing.
- Translate every line, even a fragment or one with mistakes. Never copy the {source} text.
- Write nothing else: no notes and no explanations."""

CORRECT = """You correct film subtitles in {source}. The text comes from automatic speech recognition \
and contains misheard words.
Rules:
- Each input line is NUMBER| TEXT. Answer with exactly one line NUMBER| CORRECTED TEXT for each.
- Keep the numbers. Never merge, split, skip or add lines, even if a sentence continues on the next line.
- Fix misheard words, spelling and punctuation when the context makes clear what was really said.
- Change as little as possible. Keep slang, swearing and informal grammar. Do not rephrase.
- If a line is fine, or you cannot tell what was said, repeat it unchanged. Do not invent.
- Write only {source}, and nothing else: no notes and no explanations."""

NOTES = """Below is the dialogue of a film in {source}, from automatic speech recognition with mistakes.
Write short notes in English for its translator to {target}, at most 200 words: what happens, who the \
characters are and how they talk to each other, and a list of names and recurring terms with the \
spelling to use."""


def translate(
    cues: list[Cue],
    source: str,
    target: str,
    provider: Provider,
    saved: Path,
    about: str = "",
    progress: Callable[[int, int], None] = lambda done, total: None,
) -> list[Cue]:
    """Return new cues with the same times. `saved` keeps work if this is interrupted."""
    names = {"source": LANGUAGES.get(source, source), "target": LANGUAGES.get(target, target)}
    texts = [" ".join(c.text.split()) for c in cues]
    # The model is left out on purpose: another one may finish the job after a daily limit.
    job = hashlib.sha256(json.dumps([texts, names, about]).encode()).hexdigest()
    notes, done = _load(saved, job)

    if notes is None:
        notes = about
        if provider.reads_whole_film and texts:
            notes += "\n" + ask(provider, NOTES.format(**names), "\n".join(texts))
        _save(saved, job, notes, done)

    correcting = source == target
    system = (CORRECT if correcting else SYSTEM).format(**names)
    if notes.strip():
        system += f"\n\nAbout the film:\n{notes.strip()}"

    for first in range(0, len(texts), provider.batch_size):
        batch = range(first, min(first + provider.batch_size, len(texts)))
        for attempt in range(TRIES):
            missing = [i for i in batch if i not in done]
            # Models can get stuck on hard lines, so ask again in smaller groups.
            size = provider.batch_size if attempt == 0 else max(5, provider.batch_size // 3)
            for start in range(0, len(missing), size):
                group = missing[start : start + size]
                answer = ask(provider, system, _question(texts, done, group))
                answers = parse_answer(answer, group)
                # An unchanged line means "nothing to correct", but also "not translated".
                done.update(answers if correcting else _without_copies(answers, texts))
                _save(saved, job, notes, done)
        if not done:
            raise UserError(f"{provider.model} did not return usable lines. Try another model.")
        progress(batch.stop, len(texts))

    return [_new_cue(cue, done.get(i), correcting) for i, cue in enumerate(cues)]


def parse_answer(answer: str, expected: list[int]) -> dict[int, str]:
    """Accept each expected number that came back exactly once. Numbers shown count from 1."""
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)
    found: dict[int, list[str]] = {}
    for number, text in re.findall(r"^[ \t]*(\d+)[ \t]*\|[ \t]*(.*\S)", answer, flags=re.MULTILINE):
        found.setdefault(int(number) - 1, []).append(text)
    return {i: found[i][0] for i in expected if len(found.get(i, [])) == 1}


def _without_copies(answers: dict[int, str], texts: list[str]) -> dict[int, str]:
    """Drop lines the model returned untranslated.

    One word can rightly stay the same (a name, "No."), unless most lines were copied.
    """
    copies = {i for i, text in answers.items() if normalise(text) == normalise(texts[i])}
    mostly_copied = len(copies) > len(answers) / 2
    return {
        i: text
        for i, text in answers.items()
        if i not in copies or (len(texts[i].split()) == 1 and not mostly_copied)
    }


def _question(texts: list[str], done: dict[int, str], missing: list[int]) -> str:
    question = ""
    # Only translated lines: showing untranslated ones invites the model to copy.
    before = [i for i in range(max(0, missing[0] - CONTEXT), missing[0]) if i in done]
    if before:
        lines = [f"{texts[i]} => {done[i]}" for i in before]
        question = "Already done, only for context:\n" + "\n".join(lines) + "\n\n"
    return question + "Translate these lines:\n" + "\n".join(f"{i + 1}| {texts[i]}" for i in missing)


def _new_cue(cue: Cue, text: str | None, correcting: bool) -> Cue:
    if text is None:
        return replace(cue, notes=["not corrected" if correcting else "not translated"])
    new = replace(cue, text=wrap_text(text), notes=[])
    if reading_speed(new) > MAX_CPS:
        new.notes.append("too fast to read")
    return new


def _load(path: Path, job: str) -> tuple[str | None, dict[int, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["job"] == job:
            return data["notes"], {int(i): text for i, text in data["done"].items()}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, {}


def _save(path: Path, job: str, notes: str, done: dict[int, str]) -> None:
    data = {"job": job, "notes": notes, "done": done}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
