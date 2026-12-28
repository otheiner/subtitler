"""The command line: subtitler film.mp4 --lang cs --translate en"""

import argparse
import json
import os
import signal
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from tqdm import tqdm

from .audio import extract_audio
from .cleanup import Removed, clean
from .engine import Engine, FasterWhisperEngine
from .errors import UserError
from .formatting import make_cues
from .models import Cue, Segment
from .progress import Checkpoint
from .providers import PRESETS, Provider, choose_provider, load_settings
from .srt import read_srt, timestamp, write_srt
from .translate import translate


# Set by the web page, which runs this program and reads its output.
FOR_WEB_PAGE = "SUBTITLER_FOR_WEB_PAGE"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="subtitler", description="Create subtitles for your own video files, offline. "
        "Without any arguments, a local web page opens."
    )
    parser.add_argument("video", type=Path, help="the video file, or an .srt file to translate")
    parser.add_argument(
        "--lang",
        required=True,
        help='language spoken in the film, such as cs or en; "auto" guesses, and can be wrong',
    )
    parser.add_argument(
        "--model",
        default="large-v3-turbo",
        help="Whisper model (default: %(default)s); small or base are faster but less accurate",
    )
    parser.add_argument("-o", "--output", type=Path, help="name of the finished file; default: next to the video, film.cs.srt "
        "or, when translating, film.en.srt")
    parser.add_argument("--audio-track", type=int, default=1, metavar="N", help="default: 1")
    parser.add_argument(
        "--no-vad",
        action="store_true",
        help="also transcribe parts where no speech was found; can recover quiet lines, "
        "but gives more invented text",
    )
    parser.add_argument("--force", action="store_true", help="replace an existing subtitle file")
    parser.add_argument("--restart", action="store_true", help="ignore saved progress")
    group = parser.add_argument_group("translation")
    group.add_argument("--translate", metavar="LANG", help="also write subtitles in this language, such as en; "
        "the same language as --lang corrects the text instead")
    group.add_argument(
        "--provider",
        choices=list(PRESETS),
        help="ollama is free and runs on this computer; the others are online services "
        "and receive the dialogue text (default: from .env, otherwise ollama)",
    )
    group.add_argument("--translate-model", metavar="NAME", help="default: from .env")
    group.add_argument(
        "--about", default="", metavar="TEXT", help="what the film is about, and names; improves translation"
    )
    args = parser.parse_args(argv)
    if args.audio_track < 1:
        parser.error("--audio-track counts from 1")
    return args


def main(argv: list[str] | None = None, make_engine: Callable[[str], Engine] = FasterWhisperEngine) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        from .web import serve

        return serve()

    args = parse_args(argv)
    listen_for_stop()
    try:
        run(args, make_engine)
    except (UserError, OSError, ValueError, RuntimeError) as error:
        say(f"Error: {error}")
        return 1
    except KeyboardInterrupt:
        say("\nStopped. Finished work is kept: the same command continues where it ended.")
        return 130
    return 0


_stop_requested = False


def listen_for_stop() -> None:
    """Stop on Ctrl+C, and on the signals that the web page sends.

    Python normally only raises KeyboardInterrupt, and that gets lost if it happens while
    an object is being deleted. So we also remember it, and ProgressBar.update() checks.
    """
    global _stop_requested
    _stop_requested = False

    def stop(*_) -> None:
        global _stop_requested
        _stop_requested = True
        raise KeyboardInterrupt

    names = ["SIGINT"]
    if os.environ.get(FOR_WEB_PAGE):
        # SIGHUP: the terminal window was closed. SIGBREAK: "Stop" on Windows.
        names += ["SIGHUP", "SIGBREAK"]
    for name in names:
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)


def run(args: argparse.Namespace, make_engine: Callable[[str], Engine]) -> None:
    video: Path = args.video
    if not video.is_file():
        raise UserError(f"File not found: {video}")
    if args.output and args.output.resolve() == video.resolve():
        raise UserError("The output file is the input file itself. Choose another name.")

    # Find problems with translation now, not after an hour of transcription.
    provider = None
    if args.translate:
        provider = choose_provider(load_settings(), args.provider, args.translate_model)
        check_output(translation_path(args, args.lang.lower()), args.force)

    if video.suffix.lower() == ".srt":
        if not provider:
            raise UserError("To translate a subtitle file, add for example --translate en")
        translate_cues(args, provider, read_srt(video), args.lang.lower())
        return

    wanted_language = None if args.lang.lower() == "auto" else args.lang.lower()
    if wanted_language or (args.output and not args.translate):
        check_output(transcription_path(args, wanted_language or ""), args.force)

    segments, language = transcribe(args, wanted_language, make_engine)
    segments, removed = clean(segments, language)
    cues = make_cues(segments)
    output = transcription_path(args, language)
    write_srt(cues, output)
    checkpoint_for(args).delete()
    report(cues, removed)
    say_saved(cues, output, f"Transcription only ({language})" if provider else "Subtitles")

    if provider and cues:
        try:
            translate_cues(args, provider, cues, language)
        except (UserError, KeyboardInterrupt):
            say(
                f"\nThe translation is not finished. To continue it, use {output} "
                "instead of the video, with the same other settings."
            )
            raise


def translate_cues(args: argparse.Namespace, provider: Provider, cues: list[Cue], source: str) -> None:
    output = translation_path(args, source)
    where = "the dialogue text is sent to this online service" if provider.online else "on this computer"
    correcting = source == args.translate.lower()
    if correcting:
        say(
            "\nNote: both languages are the same, so the text is corrected instead of translated. "
            "The model only sees text, not the sound: a correction can read well and still be wrong."
        )
    say(f"\n{'Correcting' if correcting else 'Translating'} with {provider.name}, {provider.model} ({where})...")
    saved = output.with_name(f"{output.name}.partial.json")
    with ProgressBar(1.0, "Correcting" if correcting else "Translating") as show:
        translated = translate(
            cues, source, args.translate.lower(), provider, saved, args.about,
            progress=lambda done, total: show.update(done / total),
        )  # fmt: skip
        show.finish("Corrected" if correcting else "Translated")
    write_srt(translated, output)
    saved.unlink(missing_ok=True)
    report(translated, [])
    say_saved(translated, output, f"{'Corrected text' if correcting else 'Translation'} ({args.translate.lower()})")


def translation_path(args: argparse.Namespace, source: str) -> Path:
    """film.mp4, film.cs.srt and film.transcription.cs.srt all give film.en.srt.

    Correcting Czech gives film.corrected.cs.srt, so the original is never replaced.
    """
    if args.output:
        return args.output
    stem = args.video.stem
    if args.video.suffix.lower() == ".srt":
        stem = stem.removesuffix(f".{source}").removesuffix(".transcription")
    target = args.translate.lower()
    return args.video.with_name(f"{stem}.corrected.{target}.srt" if source == target else f"{stem}.{target}.srt")


def transcription_path(args: argparse.Namespace, language: str) -> Path:
    """Without translation this is the result, film.cs.srt or the name given with -o.

    With translation it is only a step on the way: film.transcription.cs.srt.
    """
    if not args.translate:
        return args.output or args.video.with_name(f"{args.video.stem}.{language}.srt")
    base = args.output or args.video
    stem = base.stem.removesuffix(f".{args.translate.lower()}")
    path = base.with_name(f"{stem}.transcription.{language}.srt")
    if path == args.output:
        raise UserError(f"{path.name} is the name for the transcription. Choose another name for the result.")
    return path


def check_output(path: Path, force: bool) -> None:
    if not path.parent.is_dir():
        raise UserError(f"Folder not found: {path.parent}")
    if path.exists() and not force:
        how = "Tick “Replace existing subtitle files”" if os.environ.get(FOR_WEB_PAGE) else "Use --force"
        raise UserError(f"{path} already exists. {how} to replace it.")


def checkpoint_for(args: argparse.Namespace) -> Checkpoint:
    info = args.video.stat()
    settings = {
        "size": info.st_size,
        "modified": info.st_mtime,
        "model": args.model,
        "lang": args.lang.lower(),
        "vad": not args.no_vad,
        "audio_track": args.audio_track,
    }
    folder = args.output.parent if args.output else args.video.parent
    return Checkpoint(folder / f"{args.video.name}.partial.jsonl", settings)


def transcribe(
    args: argparse.Namespace, language: str | None, make_engine: Callable[[str], Engine]
) -> tuple[list[Segment], str]:
    checkpoint = checkpoint_for(args)
    offset = 0.0
    if not args.restart and checkpoint.load():
        offset = checkpoint.segments[-1].end
        language = checkpoint.language
        say(f"Continuing from {timestamp(offset)[:8]}.")

    with tempfile.TemporaryDirectory(prefix="subtitler-") as folder:
        wav = Path(folder) / "audio.wav"
        say("Extracting audio...")
        extract_audio(args.video, wav, start=offset, track=args.audio_track)
        say(f"Loading model {args.model} (downloaded on first use)...")
        engine = make_engine(args.model)
        say("Listening for speech...")
        result = engine.transcribe(wav, language, vad=not args.no_vad)
        if language is None:
            say(
                f"Detected language: {result.language} ({result.language_probability:.0%} sure). "
                "If that is wrong, press Ctrl+C and set it with --lang."
            )
            check_output(transcription_path(args, result.language), args.force)
            if args.translate:
                check_output(translation_path(args, result.language), args.force)

        checkpoint.start(result.language)
        with ProgressBar(result.duration) as show:
            for segment in result.segments:
                show.update(segment.end)
                checkpoint.add(shift(segment, offset))
            show.finish()
    return checkpoint.segments, result.language


def shift(segment: Segment, seconds: float) -> Segment:
    """The audio of a resumed film starts at 0, so move times to their place in the film."""
    segment.start += seconds
    segment.end += seconds
    for word in segment.words:
        word.start += seconds
        word.end += seconds
    return segment


class ProgressBar:
    """Whisper gives each sentence its time in the film, so that time shows how far it is.

    It works through about half a minute of sound at once, so the bar moves in steps.
    """

    def __init__(self, duration: float, label: str = "Transcribing"):
        self.label = label
        self.duration = max(duration, 0.001)
        self.began = time.monotonic()
        self.bar = tqdm(
            total=100,
            desc=label,
            bar_format="{desc}: {percentage:3.0f}%|{bar}| {elapsed} passed{postfix}",
            disable=None,  # no bar when the output goes to a file or to the web page
            leave=False,
        )

    def update(self, position: float) -> None:
        if _stop_requested:
            raise KeyboardInterrupt
        done = min(position / self.duration, 1.0)
        elapsed = time.monotonic() - self.began
        left = f"about {_duration(elapsed / done - elapsed)} left" if done > 0.01 else ""
        tell_web_page(progress=done, step=f"{self.label}: {done:.0%}" + (left and f", {left}"))
        if not self.bar.disable:
            self.bar.set_postfix_str(left, refresh=False)
            self.bar.n = 100 * done
            self.bar.refresh()

    def __enter__(self) -> "ProgressBar":
        return self

    def __exit__(self, *error) -> None:
        self.bar.close()  # also after Ctrl+C

    def finish(self, label: str = "Transcribed") -> None:
        self.bar.close()
        say(f"{label} in {_duration(time.monotonic() - self.began)}.")


def _duration(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min" if minutes >= 5 else f"{minutes}:{secs:02} min"


def report(cues: list[Cue], removed: list[Removed]) -> None:
    if removed:
        say("\nRemoved as invented text:")
        for item in removed:
            say(f"  {timestamp(item.start)[:8]}  {item.text}  ({item.reason})")
    doubtful = [cue for cue in cues if cue.notes]
    if doubtful:
        say("\nPlease check these lines:")
        for cue in doubtful:
            text = cue.text.replace("\n", " ")
            say(f"  {timestamp(cue.start)[:8]}  {text}  ({', '.join(cue.notes)})")


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def say_saved(cues: list[Cue], path: Path, label: str) -> None:
    say(f"\n{label}: saved {len(cues)} subtitles to {path}")
    tell_web_page(saved=str(path.resolve()), label=label)


def tell_web_page(**data) -> None:
    """Lines starting with @ are for the web page and are not shown to people."""
    if os.environ.get(FOR_WEB_PAGE):
        say("@" + json.dumps(data))


if __name__ == "__main__":
    raise SystemExit(main())
