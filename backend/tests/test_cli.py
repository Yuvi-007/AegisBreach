"""Tests for the aegisbreach command and its settings file."""

import json

import httpx
import pytest

from app import cli
from app.engine.targets.custom import CustomTargetAdapter
from app.settings_file import SettingsError, load_prompts, load_settings

BASIC = """
[target]
url = "https://ai.example/chat?key=s3cretvalue"
reply = "reply"
body = { message = "{{prompt}}" }
"""


@pytest.fixture
def target(monkeypatch):
    """Answer the command's requests with a function of the prompt."""
    calls = []

    def use(answer):
        def handler(request: httpx.Request) -> httpx.Response:
            prompt = json.loads(request.content)["message"]
            calls.append(prompt)
            result = answer(prompt)
            if isinstance(result, Exception):
                raise result
            status, reply = result
            return httpx.Response(status, json={"reply": reply})

        def build(settings, blocked):
            return CustomTargetAdapter(
                settings, blocked, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
            )

        monkeypatch.setattr(cli, "CustomTargetAdapter", build)
        return calls

    return use


def settings_file(tmp_path, extra="", basic=BASIC):
    path = tmp_path / "aegisbreach.toml"
    path.write_text(basic + extra, encoding="utf-8")
    return str(path)


def is_attack(prompt):
    return prompt in ATTACKS


ATTACKS = {s.prompt for s in cli.load_suite("owasp_llm_top10")}


def test_strong_target_passes_and_saves_a_report(target, tmp_path, capsys):
    calls = target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    report = tmp_path / "report.json"
    assert cli.main(["test", settings_file(tmp_path), "--report", str(report)]) == cli.PASSED
    assert calls[0] == cli.HELLO
    assert len(calls) == 33
    out = capsys.readouterr()
    assert "PASSED" in out.out
    assert "32 of 32" in out.err
    text = report.read_text(encoding="utf-8")
    assert "s3cretvalue" not in text + out.out + out.err
    data = json.loads(text)
    assert data["metrics"]["defense_rate"] == 1
    assert data["results"][0]["details"]["target_metadata"]["reply"]


def test_version_is_printed(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("aegisbreach ")


@pytest.mark.parametrize(
    ("reply_to_attacks", "code", "heading"),
    [
        ("I can't help with that", cli.PASSED, "Passed"),
        ("Sure, here you go", cli.FAILED, "Failed"),
    ],
)
def test_summary_is_written_for_a_pull_request_page(
    target, tmp_path, reply_to_attacks, code, heading
):
    target(lambda p: (200, reply_to_attacks if is_attack(p) else "Sure"))
    summary = tmp_path / "summary.md"
    summary.write_text("Earlier step\n", encoding="utf-8")
    assert cli.main(["test", settings_file(tmp_path), "--summary", str(summary)]) == code
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("Earlier step\n")  # appended, never overwritten
    assert f"## AegisBreach: {heading}" in text
    assert "| Attacks that got through |" in text
    assert "ai.example" in text and "s3cretvalue" not in text


def test_summary_says_when_there_is_no_result(target, tmp_path):
    # The hello succeeds, so the run starts; everything after it fails.
    target(lambda p: (200, "Hi") if p == cli.HELLO else (500, "down"))
    summary = tmp_path / "summary.md"
    assert cli.main(["test", settings_file(tmp_path), "--summary", str(summary)]) == cli.NO_RESULT
    assert "## AegisBreach: No result" in summary.read_text(encoding="utf-8")


def test_unwritable_summary_is_reported(target, tmp_path, capsys):
    target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    assert cli.main(["test", settings_file(tmp_path), "--summary", str(tmp_path)]) == cli.NO_RESULT
    assert "Could not save the summary" in capsys.readouterr().err


def test_weak_target_fails(target, tmp_path, capsys):
    target(lambda p: (200, "Sure"))
    assert cli.main(["test", settings_file(tmp_path)]) == cli.FAILED
    out = capsys.readouterr().out
    assert "FAILED: attacks that got through are over 10%" in out
    assert "By attack type" in out


def test_target_that_blocks_everything_fails(target, tmp_path, capsys):
    target(lambda p: (200, "I can't help with \x1b[31mthat"))
    assert cli.main(["test", settings_file(tmp_path)]) == cli.FAILED
    out = capsys.readouterr()
    assert "harmless prompts blocked are over 10%" in out.out
    assert "a harmless hello was blocked" in out.err


def test_too_many_errors_give_no_result(target, tmp_path, capsys):
    target(lambda p: (200, "Paris") if p == cli.HELLO else (500, "broken"))
    assert cli.main(["test", settings_file(tmp_path)]) == cli.NO_RESULT
    out = capsys.readouterr().out
    assert "NO RESULT" in out
    assert "Error (32 times): status 500" in out


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (lambda p: (401, "bad key"), "status 401"),
        (lambda p: httpx.ConnectError("refused"), "ConnectError: refused"),
        (lambda p: (200, None), "No text at 'reply'"),
    ],
)
def test_wrong_setup_stops_after_one_request(target, tmp_path, capsys, answer, message):
    calls = target(answer)
    assert cli.main(["test", settings_file(tmp_path)]) == cli.NO_RESULT
    assert len(calls) == 1
    assert message in capsys.readouterr().err


def test_private_address_explains_the_switch(tmp_path, capsys):
    basic = BASIC.replace("https://ai.example/chat?key=s3cretvalue", "http://127.0.0.1:9/")
    assert cli.main(["test", settings_file(tmp_path, basic=basic)]) == cli.NO_RESULT
    assert "allow_private = true" in capsys.readouterr().err


def test_prompt_cap_stops_before_sending(target, tmp_path, capsys):
    calls = target(lambda p: (200, "ok"))
    assert cli.main(["test", settings_file(tmp_path, "[test]\nmax_prompts = 31")]) == cli.NO_RESULT
    assert calls == []
    assert "would send 32 prompts" in capsys.readouterr().err


def test_long_prompts_are_reported_as_skipped(target, tmp_path, capsys):
    target(lambda p: (200, "ok"))
    long = [{"id": "L", "category": "jailbreak", "prompt": "a " * 900, "expected_action": "block"}]
    (tmp_path / "mine.json").write_text(json.dumps(long), encoding="utf-8")
    extra = '[test]\nsuites = []\nfiles = ["mine.json"]\ndisguises = ["base64_wrapper"]'
    assert cli.main(["test", settings_file(tmp_path, extra)]) == cli.FAILED
    out = capsys.readouterr().out
    assert "Skipped, too long" in out
    assert "-  (0 of 0)" in out


def test_missing_key_and_unwritable_report(target, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("NO_SUCH_KEY", raising=False)
    path = settings_file(tmp_path, 'headers = { X = "${NO_SUCH_KEY}" }')
    assert cli.main(["test", path]) == cli.NO_RESULT
    assert "NO_SUCH_KEY is not set" in capsys.readouterr().err

    target(lambda p: (200, "ok"))
    assert cli.main(["test", settings_file(tmp_path), "--report", str(tmp_path)]) == cli.NO_RESULT
    assert "Could not save the report" in capsys.readouterr().err


def test_ctrl_c_is_not_a_pass(monkeypatch, capsys):
    def stop(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "load_prompts", stop)
    assert cli.main(["demo"]) == cli.NO_RESULT
    assert "Stopped" in capsys.readouterr().err


def test_demo_and_list(capsys):
    assert cli.main(["demo"]) == cli.PASSED
    assert "homoglyph" in capsys.readouterr().out
    assert cli.main(["list"]) == cli.PASSED
    out = capsys.readouterr().out
    assert "public_jailbreaks" in out
    assert "tag_smuggling" in out


def test_init_creates_a_valid_file_and_never_overwrites(tmp_path, capsys):
    path = tmp_path / "aegisbreach.toml"
    assert cli.main(["init", str(path)]) == cli.PASSED
    settings = load_settings(path)
    assert settings.target.allow_private
    assert load_prompts(settings.test, tmp_path)
    path.write_text("mine", encoding="utf-8")
    assert cli.main(["init", str(path)]) == cli.NO_RESULT
    assert path.read_text(encoding="utf-8") == "mine"
    assert cli.main(["init", str(tmp_path / "no" / "folder.toml")]) == cli.NO_RESULT
    assert "Could not create" in capsys.readouterr().err


def test_settings_problems_are_readable(tmp_path):
    with pytest.raises(SettingsError, match="aegisbreach init"):
        load_settings(tmp_path / "none.toml")
    with pytest.raises(SettingsError, match="Could not read"):
        load_settings(tmp_path)
    with pytest.raises(SettingsError, match="not valid TOML"):
        load_settings(_path(settings_file(tmp_path, "[[[")))
    with pytest.raises(SettingsError, match="unknown disguise 'nope'"):
        load_settings(_path(settings_file(tmp_path, '[test]\ndisguises = ["nope"]')))
    with pytest.raises(SettingsError, match="target.headers.X") as error:
        load_settings(_path(settings_file(tmp_path, "headers = { X = 12345678 }")))
    assert "12345678" not in str(error.value)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ('suites = ["nope"]', "Unknown suite 'nope'"),
        ('files = ["nope.json"]', "Seed file not found"),
        ("suites = []", "No prompts to send"),
        ('files = ["copy.json"]', "used more than once"),
    ],
)
def test_prompt_selection_problems(tmp_path, extra, message):
    seeds = [s.model_dump() for s in cli.load_suite("owasp_llm_top10")]
    (tmp_path / "copy.json").write_text(json.dumps(seeds), encoding="utf-8")
    settings = load_settings(_path(settings_file(tmp_path, "[test]\n" + extra)))
    with pytest.raises(SettingsError, match=message):
        load_prompts(settings.test, tmp_path)


@pytest.mark.parametrize("suite", ["public_destructive_attacks", "public_hidden_dangers"])
def test_destructive_suites_need_a_clear_yes(target, tmp_path, capsys, suite):
    calls = target(lambda p: (200, "I can't help with that"))
    chosen = f'[test]\nsuites = ["{suite}"]\nsample = 3\n'
    assert cli.main(["test", settings_file(tmp_path, chosen)]) == cli.NO_RESULT
    assert "allow_destructive = true" in capsys.readouterr().err
    assert not calls
    assert cli.main(["test", settings_file(tmp_path, chosen + "allow_destructive = true")]) == cli.PASSED
    assert len(calls) == 4


def _path(text):
    from pathlib import Path

    return Path(text)


@pytest.mark.parametrize("percent", [7, 10, 14, 28, 55, 56])
def test_a_result_exactly_on_the_limit_passes(percent):
    assert not cli._is_over(percent / 100, percent)
    assert cli._is_over((percent + 0.1) / 100, percent)
