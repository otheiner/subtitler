"""Step 1: take the audio out of the video with FFmpeg."""

import shutil
import subprocess
from pathlib import Path

from .errors import UserError


def extract_audio(video: Path, wav: Path, start: float = 0.0, track: int = 1) -> None:
    """Write 16 kHz mono WAV, the format Whisper works with.

    `start` skips the beginning (used to resume). `track` counts from 1.
    """
    if not shutil.which("ffmpeg"):
        raise UserError("FFmpeg was not found. Install it first (on a Mac: brew install ffmpeg).")

    command = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    if start > 0:
        command += ["-ss", f"{start:.3f}"]
    command += [
        "-i", str(video.resolve()),
        "-map", f"0:a:{track - 1}",
        # WAV has no timestamps. If the sound starts later than the picture, or has
        # holes, fill them with silence; otherwise every later subtitle is too early.
        "-af", "aresample=async=1:first_pts=0",
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(wav),
    ]  # fmt: skip
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode == 0:
        return
    if "matches no streams" in result.stderr:
        raise UserError(f"{video.name} has no audio track number {track}.")
    raise UserError(f"FFmpeg could not read {video.name}:\n{result.stderr.strip()}")
