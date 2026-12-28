"""Translation with a pretend model: no network, no key."""

import io
import json
import re
import urllib.error

import pytest

from subtitler import cli, providers, translate as module
from subtitler.errors import UserError
from subtitler.models import Cue
from subtitler.providers import PRESETS, Provider, choose_provider, load_settings
from subtitler.srt import read_srt, write_srt
from subtitler.translate import parse_answer, translate


def cues(count):
    return [Cue(i * 2, i * 2 + 1.5, f"věta {i + 1}") for i in range(count)]


def small(**changes):
    return Provider(**{"name": "test", "base_url": "http://test", "model": "m", "batch_size": 5, "reads_whole_film": False, **changes})


@pytest.fixture
def model(monkeypatch):
    """Answers every line; `skip` holds numbers it leaves out the first time."""

    class Model:
        skip: set = set()
        fail_at = None
        questions: list = []

        def __call__(self, provider, system, user):
            self.questions.append((system, user))
            if len(self.questions) == self.fail_at:
                raise UserError("busy")
            numbers = [int(n) for n in re.findall(r"^(\d+)\| ", user, re.M)]
            answer = "\n".join(f"{n}| line {n}" for n in numbers if n not in self.skip)
            self.skip = set()
            return answer

    fake = Model()
    fake.questions = []
    monkeypatch.setattr(module, "ask", fake)
    return fake


def test_times_stay_and_text_changes(model, tmp_path):
    source = cues(12)
    result = translate(source, "cs", "en", small(), tmp_path / "p")
    assert [(c.start, c.end) for c in result] == [(c.start, c.end) for c in source]
    assert [c.text for c in result] == [f"line {i}" for i in range(1, 13)]
    assert len(model.questions) == 3
    assert "-->" not in str(model.questions)
    assert "věta 5 => line 5" in model.questions[1][1]  # earlier lines as context


def test_missing_lines_are_asked_again(model, tmp_path):
    model.skip = {2, 4}
    result = translate(cues(5), "cs", "en", small(), tmp_path / "p")
    assert [c.text for c in result] == [f"line {i}" for i in range(1, 6)]
    assert re.findall(r"^(\d+)\|", model.questions[1][1], re.M) == ["2", "4"]


def test_continues_after_failure(model, tmp_path):
    model.fail_at = 3
    with pytest.raises(UserError):
        translate(cues(15), "cs", "en", small(), tmp_path / "p")
    other = small(model="other")  # for example after a daily limit
    result = translate(cues(15), "cs", "en", other, tmp_path / "p")
    assert len(model.questions) == 4  # two batches were kept
    assert result[0].text == "line 1" and result[14].text == "line 15"


def test_line_that_never_comes_back_keeps_original(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "ask", lambda *a: "1| one")
    result = translate(cues(2), "cs", "en", small(), tmp_path / "p")
    assert (result[1].text, result[1].notes) == ("věta 2", ["not translated"])


def test_copied_lines_are_asked_again_then_flagged(monkeypatch, tmp_path):
    questions = []

    def copies(provider, system, user):
        questions.append(user)
        return "1| one\n2| Věta 2.\n3| three"

    monkeypatch.setattr(module, "ask", copies)
    result = translate(cues(3), "cs", "en", small(), tmp_path / "p")
    assert len(questions) == 3
    assert [c.notes for c in result] == [[], ["not translated"], []]


def test_correcting_accepts_unchanged_lines(model, monkeypatch, tmp_path):
    systems = []

    def correct(provider, system, user):
        systems.append(system)
        return "1| věta 1\n2| Věta dvě.\n3| věta 3"

    monkeypatch.setattr(module, "ask", correct)
    result = translate(cues(3), "cs", "cs", small(), tmp_path / "p")
    assert [c.text for c in result] == ["věta 1", "Věta dvě.", "věta 3"]
    assert not any(c.notes for c in result)
    assert len(systems) == 1 and "correct film subtitles in Czech" in systems[0]


def test_correct_an_srt_file_keeps_the_original(model, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "choose_provider", lambda *a: small())
    source = tmp_path / "film.cs.srt"
    write_srt(cues(3), source)
    before = source.read_bytes()
    assert cli.main([str(source), "--lang", "cs", "--translate", "cs"]) == 0
    assert source.read_bytes() == before
    assert read_srt(tmp_path / "film.corrected.cs.srt")[0].text == "line 1"
    assert "corrected instead of translated" in capsys.readouterr().err


def test_single_word_may_stay_the_same(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "ask", lambda *a: "1| Petr!\n2| two\n3| three")
    source = [Cue(0, 2, "Petr!")] + cues(3)[1:]
    assert translate(source, "cs", "en", small(), tmp_path / "p")[0].notes == []


def test_useless_model_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "ask", lambda *a: "Sure! Here you go.")
    with pytest.raises(UserError, match="usable"):
        translate(cues(2), "cs", "en", small(), tmp_path / "p")


def test_long_line_is_wrapped_and_flagged(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "ask", lambda *a: "1| Maybe.\n2| " + "word " * 30)
    first, second = translate(cues(2), "cs", "en", small(), tmp_path / "p")
    assert first.text == "Maybe." and first.notes == []
    assert second.text.count("\n") == 1 and "too fast to read" in second.notes


def test_parse_answer():
    answer = "<think>1| no</think>Sure:\n 1 | A\n2| B\n2| B again\n9| extra\n3|\n4| D"
    assert parse_answer(answer, [0, 1, 2, 3]) == {0: "A", 3: "D"}


def test_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (tmp_path / ".env").write_text('# note\nTRANSLATE_PROVIDER=gemini\nGEMINI_API_KEY="abc"\n')
    settings = load_settings(tmp_path)
    provider = choose_provider(settings, None, None)
    assert (provider.name, provider.key, provider.online) == ("gemini", "abc", True)
    assert "abc" not in repr(provider)


def test_missing_key_model_and_url():
    with pytest.raises(UserError, match="GEMINI_API_KEY"):
        choose_provider({}, "gemini", None)
    with pytest.raises(UserError, match="Choose a model"):
        choose_provider({"OPENAI_API_KEY": "k"}, "openai", None)
    with pytest.raises(UserError, match="CUSTOM_BASE_URL"):
        choose_provider({}, "custom", "m")


def test_model_setting_is_not_used_for_another_provider():
    settings = {"TRANSLATE_PROVIDER": "ollama", "TRANSLATE_MODEL": "llama", "GEMINI_API_KEY": "k"}
    assert choose_provider(settings, "gemini", None).model == PRESETS["gemini"].model


def test_ollama_cloud_models_count_as_online():
    assert not Provider("ollama", "", "qwen3.5:4b").online
    assert Provider("ollama", "", "big:120b-cloud").online


def test_busy_service_is_retried_and_key_is_hidden(monkeypatch, capsys):
    calls, waits = [], []

    def open_(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise urllib.error.HTTPError("u", 429, "", {"Retry-After": "7"}, io.BytesIO(b"slow down"))
        if len(calls) == 2:
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": "hi"}}]}).encode())
        raise urllib.error.HTTPError("u", 401, "", {}, io.BytesIO(b"bad key SECRET"))

    monkeypatch.setattr(providers._opener, "open", open_)
    monkeypatch.setattr(providers.time, "sleep", waits.append)
    assert providers.ask(small(key="SECRET"), "s", "u") == "hi"
    assert waits == [7]
    assert "again in 7 seconds" in capsys.readouterr().err
    with pytest.raises(UserError) as error:
        providers.ask(small(key="SECRET"), "s", "u")
    assert "401" in str(error.value) and "SECRET" not in str(error.value)
    assert len(calls) == 3


def test_daily_limit_is_not_retried(monkeypatch):
    def open_(request, timeout):
        body = b'{"message": "requests per day limit exceeded", "quotaId": "GenerateRequestsPerDay"}'
        raise urllib.error.HTTPError("u", 429, "", {}, io.BytesIO(body))

    monkeypatch.setattr(providers._opener, "open", open_)
    monkeypatch.setattr(providers.time, "sleep", lambda s: pytest.fail("waited"))
    with pytest.raises(UserError, match="daily limit"):
        providers.ask(small(), "s", "u")


def test_translate_an_srt_file(model, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "choose_provider", lambda *a: small())
    source = tmp_path / "film.cs.srt"
    write_srt(cues(3), source)
    assert cli.main([str(source), "--lang", "cs", "--translate", "en"]) == 0
    result = read_srt(tmp_path / "film.en.srt")
    assert [c.text for c in result] == ["line 1", "line 2", "line 3"]
    assert [c.start for c in result] == [0, 2, 4]
    assert not list(tmp_path.glob("*.partial.json"))


def test_read_srt_variants(tmp_path):
    path = tmp_path / "a.srt"
    path.write_bytes("\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\nAhoj\r\nty\r\n\r\n2\r\n00:01:00.000 --> 00:01:01.000\r\n1984\r\n".encode())
    assert read_srt(path) == [Cue(1, 2.5, "Ahoj\nty"), Cue(60, 61, "1984")]
