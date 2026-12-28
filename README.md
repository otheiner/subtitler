# localsubs (working title)

Create subtitles for your own video files, offline. Video in, `.srt` out, with optional translation.

Speech recognition runs on your own computer with [Whisper](https://github.com/openai/whisper).
Your films and their audio are never uploaded. The internet is only used to download the speech
model, once, and for translation **if you choose an online service**: the dialogue text is then
sent to that service.

**Status:** early version. Planned next: an editor for correcting lines beside the video.

## Install

You need [FFmpeg](https://ffmpeg.org) (on a Mac: `brew install ffmpeg`) and Python 3.10 or newer.

In the folder with this README:

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

On an **Intel Mac** use Python 3.10 to 3.13. One dependency (onnxruntime) has no Intel Mac builds for later versions.

## Use the web page

```sh
.venv/bin/localsubs
```

This opens a page in your browser where you choose the film and all the settings below. The page
runs on your computer and can't be reached from other computers. Your film is read where it is,
not copied. Keep the terminal window open while you work, and press Ctrl+C there to quit.

## Use the command line

```sh
.venv/bin/localsubs film.mp4 --lang cs
```

This writes `film.cs.srt` next to the video, where players find it.

| Option | Meaning |
|---|---|
| `--lang cs` | Language spoken in the film. `auto` guesses, but can be wrong. |
| `--model small` | Another Whisper model. The default, `large-v3-turbo`, is a 1.5 GB download; `small` and `base` are smaller but less accurate. |
| `--audio-track 2` | Use another audio track. |
| `--no-vad` | Also transcribe parts where no speech was found. Can recover quiet lines, but gives more invented text. |
| `-o file.srt` | Write somewhere else. |
| `--force` | Replace an existing subtitle file. |
| `--restart` | Ignore saved progress. |

No GPU is needed. On a 2019 Intel MacBook Pro, 10 minutes of film took about 2 minutes with the
default model; older computers can be much slower. You can stop with Ctrl+C: progress is kept in a
`.partial.jsonl` file next to the subtitles, and the same command continues from there.

Whisper sometimes invents text over music or silence. Obvious cases are removed, doubtful lines
are kept, and both are listed at the end so that you can check them.

## What to expect

Clear speech comes out well. Mumbled or noisy dialogue does not: expect wrong words, some sentences
split in odd places, and mistakes that are not on the list of doubtful lines. Read through the
result before you rely on it.

## Translate

```sh
.venv/bin/localsubs film.mp4 --lang cs --translate en      # writes film.cs.srt and film.en.srt
.venv/bin/localsubs film.cs.srt --lang cs --translate en   # translates existing subtitles
```

The second form lets you correct the original subtitles first, which gives a better translation.
Timings are copied, never sent to the model. If translation is interrupted, for example by a free
tier's limit, run the second form again and it continues.

Choose who translates in a file called `.env` in the folder where you run the command
(copy `.env.example`), or with `--provider` and `--translate-model`:

| Provider | Key | Where the dialogue text goes |
|---|---|---|
| `ollama` (default) | none, free | Stays on your computer, except with Ollama's own "cloud" models |
| `gemini` | [free tier available](https://aistudio.google.com/apikey) | Google. On the free tier, Google may use it to improve its products |
| `openai` | paid | OpenAI |
| `openrouter` | some models are free | OpenRouter and the company running the chosen model |
| `custom` | depends | The address you set in `CUSTOM_BASE_URL` |

For Ollama, install it from [ollama.com](https://ollama.com) and run `ollama pull qwen3.5:4b`.
Small local models translate noticeably worse than large online ones.

`--about "Two boys go snowboarding. Names: ..."` tells the model what the film is about.
Your key stays in `.env`, which git ignores. It is only sent to the provider it belongs to.

## Tests

```sh
.venv/bin/pytest
```

They need FFmpeg, but no speech model, API key or internet.

## Licence

MIT, see [LICENSE](LICENSE).
