"""Talk to the language model that translates.

Ollama, Gemini, OpenAI, OpenRouter and many others accept the same request format
("OpenAI-compatible chat completions"), so one small client is enough for all.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from tqdm import tqdm

from .errors import UserError


@dataclass
class Provider:
    name: str
    base_url: str
    model: str = ""
    key_name: str = ""  # the setting that holds the API key
    batch_size: int = 60  # subtitles per request
    reads_whole_film: bool = True  # enough context for a summary of all dialogue
    extra: dict = field(default_factory=dict)  # added to every request
    key: str = field(default="", repr=False)

    @property
    def online(self) -> bool:
        # Ollama can also pass requests on to its own cloud models.
        return self.name != "ollama" or self.model.endswith("cloud")


PRESETS = {
    "ollama": Provider(
        "ollama",
        "http://localhost:11434/v1",
        model="qwen3.5:4b",
        batch_size=15,
        reads_whole_film=False,
        extra={"reasoning_effort": "none", "temperature": 0.2},
    ),
    "gemini": Provider(
        "gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        model="gemini-helium",
        key_name="GEMINI_API_KEY",
        batch_size=150,  # the free tier allows few requests a day (20 in December 2026)
        extra={"reasoning_effort": "low"},
    ),
    "openai": Provider("openai", "https://api.openai.com/v1", key_name="OPENAI_API_KEY"),
    "openrouter": Provider("openrouter", "https://openrouter.ai/api/v1", key_name="OPENROUTER_API_KEY"),
    "custom": Provider("custom", "", key_name="CUSTOM_API_KEY"),
}


def load_settings(folder: Path | None = None) -> dict[str, str]:
    """Read .env from the current folder. Real environment variables win."""
    settings: dict[str, str] = {}
    path = (folder or Path.cwd()) / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, equals, value = line.partition("=")
            if equals and not name.lstrip().startswith("#"):
                settings[name.strip()] = value.strip().strip("\"'")
    return settings | {k: v for k, v in os.environ.items() if v}


def choose_provider(settings: dict[str, str], name: str | None, model: str | None) -> Provider:
    chosen = (name or settings.get("TRANSLATE_PROVIDER") or "ollama").lower()
    if chosen not in PRESETS:
        raise UserError(f"Unknown provider {chosen!r}. Choose one of: {', '.join(PRESETS)}.")
    provider = Provider(**vars(PRESETS[chosen]))

    # TRANSLATE_MODEL belongs to the provider in .env, not to another one given by --provider.
    same = chosen == (settings.get("TRANSLATE_PROVIDER") or "ollama").lower()
    provider.model = model or (same and settings.get("TRANSLATE_MODEL")) or provider.model
    provider.key = settings.get(provider.key_name, "") if provider.key_name else ""
    if chosen == "custom":
        provider.base_url = settings.get("CUSTOM_BASE_URL", "").rstrip("/")
        if not provider.base_url.startswith(("http://", "https://")):
            raise UserError("Set CUSTOM_BASE_URL in .env, for example https://example.com/v1")
    elif provider.key_name and not provider.key:
        raise UserError(f"{chosen} needs an API key. Put it in .env as {provider.key_name}=...")
    if not provider.model:
        raise UserError(f"Choose a model for {chosen}: TRANSLATE_MODEL in .env, or --translate-model.")
    if chosen == "ollama":
        _check_ollama(provider)
    return provider


def _check_ollama(provider: Provider) -> None:
    """Find problems now, not after an hour of transcription."""
    try:
        with urllib.request.urlopen(f"{provider.base_url}/models", timeout=5) as response:
            installed = [m["id"] for m in json.load(response)["data"] or []]
    except (OSError, ValueError, KeyError) as error:
        raise UserError("Ollama is not running. Start the Ollama app, or choose another --provider.") from error
    if provider.model not in installed and f"{provider.model}:latest" not in installed:
        raise UserError(f"Ollama does not have this model yet. Get it with: ollama pull {provider.model}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would send the API key along to another address."""

    def redirect_request(self, *args):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def ask(provider: Provider, system: str, user: str, attempts: int = 5) -> str:
    body = {
        "model": provider.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        **provider.extra,
    }
    headers = {"Content-Type": "application/json", "User-Agent": "subtitler"}
    if provider.key:
        headers["Authorization"] = f"Bearer {provider.key}"
    request = urllib.request.Request(
        f"{provider.base_url}/chat/completions", json.dumps(body).encode(), headers
    )
    for attempt in range(1, attempts + 1):
        wait = 5 * 2 ** (attempt - 1)
        try:
            with _opener.open(request, timeout=600) as response:
                return json.load(response)["choices"][0]["message"].get("content") or ""
        except urllib.error.HTTPError as error:
            detail = " ".join(error.read().decode(errors="replace").split())
            if error.code == 429 and re.search(r"per ?day", detail, re.IGNORECASE):
                raise UserError(
                    f"The daily limit of {provider.name} for {provider.model} is used up. Finished work is "
                    "kept: try again tomorrow, or choose another translation model now."
                ) from None
            problem = f"{error.code} {detail[:400]}"
            busy = error.code == 429 or error.code >= 500
            retry_after = error.headers.get("Retry-After", "")
            if retry_after.isdigit():
                wait = min(int(retry_after), 120)
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            problem, busy = f"{type(error).__name__}: {error}", True
        if provider.key:
            problem = problem.replace(provider.key, "[key]")
        if not busy or attempt == attempts:
            break
        # Without this message, a long wait looks like a freeze.
        message = f"{provider.name} is busy or not reachable. Trying again in {wait} seconds..."
        tqdm.write(message, file=sys.stderr)  # print() would break the progress bar
        time.sleep(wait)
    raise UserError(f"{provider.name} did not answer properly: {problem}")
