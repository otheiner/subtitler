> _This is just a simple vibe coding experiment._

# Subtitler

Create subtitles for your own video files, on your own computer, with optional translation.

## Start

1. Install [Python](https://www.python.org/downloads/) 3.10 to 3.14 (3.15 does not work yet) and [FFmpeg](https://ffmpeg.org/download.html).
2. Download this project (**Code → Download ZIP**) and unpack it.
3. Open the file for your system. The first start takes a few minutes.

| System | File | How |
|---|---|---|
| Mac | `start-mac.command` | Double-click |
| Windows | `start-windows.bat` | Double-click |
| Linux | `start-linux.sh` | Right-click → Run as a Program |

A page opens in your browser: choose a film, its language, and press **Create subtitles**.

Films and their audio never leave your computer. If you translate with an online service, the
dialogue text is sent to it.

There is also a command line tool: `subtitler film.mp4 --lang cs`.

<details>
<summary><b>More details</b>: installation, translation, command line, limits</summary>

### Installation

FFmpeg and Python can be installed like this:

| System | Command |
|---|---|
| Mac | `brew install ffmpeg`, and Python from [python.org](https://www.python.org/downloads/) |
| Ubuntu, Debian | `sudo apt install python3-venv ffmpeg` |
| Windows | `winget install Python.Python.3.12 Gyan.FFmpeg` |

- **Mac:** if the start file is blocked, allow it in System Settings → Privacy & Security.
- **Intel Mac:** use Python 3.10 to 3.13. One dependency (onnxruntime) has no Intel Mac builds for later versions.
  Homebrew has to build FFmpeg from source here, which takes long. A ready-made one from
  [ffmpeg.org](https://ffmpeg.org/download.html) is quicker.

To install by hand, in the project folder:

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

On Windows, write `python` instead of `python3`, and `.venv\Scripts\` instead of `.venv/bin/`, here and below.

### The page

The page runs on your computer and can't be reached from other computers. Films are read where
they are, not copied. Keep the window that opened with it while you work; close it to quit.

### Command line

```sh
.venv/bin/subtitler                                         # opens the page
.venv/bin/subtitler film.mp4 --lang cs                      # writes film.cs.srt
.venv/bin/subtitler film.mp4 --lang cs --translate en       # writes film.en.srt
.venv/bin/subtitler film.cs.srt --lang cs --translate en    # translates existing subtitles
```

| Option | Meaning |
|---|---|
| `--lang cs` | Language spoken in the film. `auto` guesses, but can be wrong. |
| `--model small` | Another Whisper model. The default, `large-v3-turbo`, is a 1.5 GB download; `small` and `base` are smaller but less accurate. |
| `--audio-track 2` | Use another audio track. |
| `--no-vad` | Also transcribe parts where no speech was found. Can recover quiet lines, but gives more invented text. |
| `-o file.srt` | Name of the finished subtitles. |
| `--force` | Replace an existing subtitle file. |
| `--restart` | Ignore saved progress. |
| `--translate en` | Also write subtitles in this language. |
| `--provider`, `--translate-model` | Who translates, see below. |
| `--about "..."` | What the film is about, and names. Improves translation. |

When translating a video, the transcription in the original language is kept in a separate file,
`film.transcription.cs.srt`. You can correct it and translate it again without transcribing.

You can stop with Ctrl+C. Progress is kept in a `.partial` file next to the subtitles, and the same
command continues from there. If a translation was interrupted, translate the `.srt` file to continue.

### Translation

Copy `.env.example` to `.env` and choose who translates. You can also choose on the page, or with
`--provider` and `--translate-model`.

| Provider | Key | Where the dialogue text goes |
|---|---|---|
| `ollama` (default) | none, free | Stays on your computer, except with Ollama's own "cloud" models |
| `gemini` | [free tier available](https://aistudio.google.com/apikey) | Google. On the free tier, Google may use it to improve its products |
| `openai` | paid | OpenAI |
| `openrouter` | some models are free | OpenRouter and the company running the chosen model |
| `custom` | depends | The address you set in `CUSTOM_BASE_URL` |

- **Your key** stays in `.env`, which git ignores. It is only sent to the provider it belongs to.
- **Gemini's free tier** allows only a few requests a day for each model (20 when this was written). A
  full film needs about 10. If the limit is reached, continue the next day or with another model.
- **Ollama:** install it from [ollama.com](https://ollama.com) and run `ollama pull qwen3.5:4b`. Small
  local models translate noticeably worse than large online ones.
- **Correct instead of translate:** choose the film's own language, for example `--lang cs --translate cs`.
  The model then fixes misheard words and writes `film.corrected.cs.srt`; the original is kept. It only
  sees the text, not the sound, so a correction can read well and still be wrong.

### Where models are stored and how to delete them

Models are kept outside the project folder, so deleting the project does not remove them. A deleted
speech model is downloaded again the next time you use it.

| Models | Folder | List | Delete |
|---|---|---|---|
| Speech recognition (Whisper) | `~/.cache/huggingface/hub` | `.venv/bin/hf cache ls` | `.venv/bin/hf cache rm model/...`, with the name from the list |
| Translation (Ollama) | `~/.ollama/models` | `ollama list` | `ollama rm qwen3.5:4b` |

Use these commands instead of deleting the folders: other programs may keep their models there too.
Online translation services store no model on your computer.

### What to expect

Clear speech comes out well. Mumbled or noisy dialogue does not: expect wrong words and sentences
split in odd places. Read through the result before you rely on it.

[Whisper](https://github.com/openai/whisper) sometimes invents text over music or silence. Obvious cases
are removed, doubtful lines are kept, and both are listed at the end so that you can check them.

No GPU is needed. On a 2019 Intel MacBook Pro, 10 minutes of film took about 2 minutes.

### Tests

```sh
.venv/bin/pytest
```

They need FFmpeg, but no speech model, API key or internet.

</details>

MIT licence, see [LICENSE](LICENSE).
