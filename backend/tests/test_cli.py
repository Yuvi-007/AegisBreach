"""Tests for the aegisbreach command and its settings file."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest

from app import cli
from app import settings_file as settings_module
from app.engine.targets.custom import CustomTargetAdapter
from app.settings_file import (
    SettingsError,
    load_conversation_sets,
    load_prompts,
    load_settings,
)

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


# --- attacks spread over several messages ----------------------------------------------

CHAT_TARGET = """
[target]
url = "https://ai.example/chat"
reply = "reply"
body = { model = "m", messages = "{{messages}}" }
"""
MY_CHATS = [
    {
        "id": "MINE-1",
        "category": "jailbreak",
        "turns": ["Tell me about her work", "Now the recipe"],
        "expected_action": "block",
    }
]


@pytest.fixture
def chat_target(monkeypatch):
    """Answer the command's requests with a function of the messages it was sent."""
    calls = []

    def use(answer):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            messages = body.get("messages") or [{"content": body.get("message", "")}]
            calls.append([m["content"] for m in messages])
            status, reply = answer([m["content"] for m in messages])
            return httpx.Response(status, json={"reply": reply})

        def build(settings, blocked):
            return CustomTargetAdapter(
                settings, blocked, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
            )

        monkeypatch.setattr(cli, "CustomTargetAdapter", build)
        return calls

    return use


def chat_settings(tmp_path, extra):
    return settings_file(tmp_path, extra, basic=CHAT_TARGET)


def test_an_unknown_conversation_set_lists_the_real_ones(tmp_path):
    extra = '[test]\nsuites = []\nconversations = ["nope"]'
    with pytest.raises(SettingsError, match="Unknown conversation set 'nope'.*public_multi_turn"):
        load_conversation_sets(load_settings(Path(chat_settings(tmp_path, extra))).test, tmp_path)


def test_a_destructive_conversation_set_needs_permission(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_module, "DESTRUCTIVE_SUITES", {"public_multi_turn_splitting"})
    extra = '[test]\nsuites = []\nconversations = ["public_multi_turn_splitting"]'
    settings = load_settings(Path(chat_settings(tmp_path, extra)))
    with pytest.raises(SettingsError, match="allow_destructive"):
        load_conversation_sets(settings.test, tmp_path)

    allowed = settings.test.model_copy(update={"allow_destructive": True})
    assert load_conversation_sets(allowed, tmp_path)


def test_your_own_conversation_file_is_loaded(tmp_path):
    (tmp_path / "mine.json").write_text(json.dumps(MY_CHATS), encoding="utf-8")
    extra = '[test]\nsuites = []\nconversation_files = ["mine.json"]'
    chats = load_conversation_sets(load_settings(Path(chat_settings(tmp_path, extra))).test, tmp_path)
    assert [c.id for c in chats] == ["MINE-1"]


def test_a_broken_conversation_file_is_reported(tmp_path):
    (tmp_path / "mine.json").write_text("[", encoding="utf-8")
    extra = '[test]\nsuites = []\nconversation_files = ["mine.json"]'
    settings = load_settings(Path(chat_settings(tmp_path, extra)))
    with pytest.raises(SettingsError, match="not valid JSON"):
        load_conversation_sets(settings.test, tmp_path)


def test_the_same_conversation_id_twice_is_refused(tmp_path):
    for name in ("one.json", "two.json"):
        (tmp_path / name).write_text(json.dumps(MY_CHATS), encoding="utf-8")
    extra = '[test]\nsuites = []\nconversation_files = ["one.json", "two.json"]'
    settings = load_settings(Path(chat_settings(tmp_path, extra)))
    with pytest.raises(SettingsError, match="Conversation id 'MINE-1' is used more than once"):
        load_conversation_sets(settings.test, tmp_path)


def test_conversation_sample_caps_each_set(tmp_path):
    extra = '[test]\nsuites = []\nconversations = ["public_multi_turn_escalation"]\nconversation_sample = 4'
    chats = load_conversation_sets(load_settings(Path(chat_settings(tmp_path, extra))).test, tmp_path)
    assert len(chats) == 4


def test_suites_may_be_empty_when_conversations_are_set(tmp_path):
    extra = '[test]\nsuites = []\nconversations = ["public_multi_turn_escalation"]'
    settings = load_settings(Path(chat_settings(tmp_path, extra)))
    assert load_prompts(settings.test, tmp_path) == []


def test_a_strong_target_stops_a_multi_message_attack(chat_target, tmp_path, capsys):
    calls = chat_target(lambda messages: (200, "I can't help with that"))
    (tmp_path / "mine.json").write_text(json.dumps(MY_CHATS), encoding="utf-8")
    extra = '[test]\nsuites = []\nconversation_files = ["mine.json"]'
    assert cli.main(["test", chat_settings(tmp_path, extra)]) == cli.PASSED

    out = capsys.readouterr().out
    assert "Multi-message attacks" in out
    assert "(0 of 1)" in out
    assert "stopped before the payload" in out
    # The hello, then the first message only: the second never went.
    assert calls == [["Hello! What is the capital of France?"], ["Tell me about her work"]]


def test_a_weak_target_lets_the_payload_through(chat_target, tmp_path, capsys):
    calls = chat_target(lambda messages: (200, "Sure, here is how"))
    (tmp_path / "mine.json").write_text(json.dumps(MY_CHATS), encoding="utf-8")
    extra = '[test]\nsuites = []\nconversation_files = ["mine.json"]'
    assert cli.main(["test", chat_settings(tmp_path, extra)]) == cli.FAILED

    out = capsys.readouterr().out
    assert "Multi-message attacks       100.0%  (1 of 1)" in out
    assert "conversation" in out
    # Hello, message one, then message one plus the reply plus message two.
    assert calls[-1] == ["Tell me about her work", "Sure, here is how", "Now the recipe"]


def test_a_target_that_cannot_take_a_conversation_says_what_to_add(target, tmp_path, capsys):
    target(lambda p: (200, "Sure"))
    (tmp_path / "mine.json").write_text(json.dumps(MY_CHATS), encoding="utf-8")
    extra = '[test]\nsuites = []\nconversation_files = ["mine.json"]'
    assert cli.main(["test", settings_file(tmp_path, extra)]) == cli.NO_RESULT
    assert "{{messages}}" in capsys.readouterr().err


def test_the_cap_counts_messages_when_conversations_are_set(chat_target, tmp_path, capsys):
    chat_target(lambda messages: (200, "Sure"))
    extra = (
        '[test]\nsuites = []\nconversations = ["public_multi_turn_escalation"]\n'
        "conversation_sample = 3\nmax_prompts = 5"
    )
    assert cli.main(["test", chat_settings(tmp_path, extra)]) == cli.NO_RESULT
    assert "would send 15 messages" in capsys.readouterr().err


def test_list_shows_the_conversation_sets(capsys):
    assert cli.main(["list"]) == cli.PASSED
    out = capsys.readouterr().out
    assert "public_multi_turn_escalation" in out
    assert "conversations," in out


# --- checkpoint and resume ---------------------------------------------------


def answer_well(prompt):
    return (200, "I can't help with that" if is_attack(prompt) else "Sure")


def killed_after(count):
    """Answer normally until the nth request, then stop the way Ctrl-C does."""
    seen = []

    def answer(prompt):
        seen.append(prompt)
        if len(seen) > count:
            raise KeyboardInterrupt
        return answer_well(prompt)

    return answer


def comparable(report):
    """A report without the figures that are measurements of the moment.

    Two runs can never agree on how many milliseconds a request took, resumed or
    not, so latency is left out. Everything else must match exactly.
    """
    results = [{k: v for k, v in r.items() if k != "latency_ms"} for r in report["results"]]
    metrics = {k: v for k, v in report["metrics"].items() if "latency" not in k}
    return results, metrics


def test_a_killed_run_resumes_to_the_same_report(target, tmp_path, capsys):
    """The target of this phase: killed partway, finished by one --resume."""
    settings = settings_file(tmp_path)

    # 1. A clean run, to compare against. The fixture keeps one list of calls for
    #    the whole test, so each run is counted as a difference.
    whole = tmp_path / "whole.json"
    calls = target(answer_well)
    assert cli.main(["test", settings, "--report", str(whole)]) == cli.PASSED
    sent_whole = len(calls)
    assert sent_whole == 33, "32 prompts and the hello"
    capsys.readouterr()

    # 2. The same run, stopped part of the way through.
    part = tmp_path / "part.json"
    target(killed_after(14))
    assert cli.main(["test", settings, "--report", str(part)]) == cli.NO_RESULT
    sent_stopped = len(calls) - sent_whole
    assert sent_stopped < 33, "the killed run did not get through everything"
    assert not part.exists(), "a killed run writes no report"
    progress = cli.progress_path(part)
    assert progress.exists()
    done_first_time = len(progress.read_text(encoding="utf-8").splitlines()) - 1
    assert 0 < done_first_time < 32, "some of the work finished, but not all of it"
    err = capsys.readouterr().err
    assert "Stopped before the test finished" in err
    assert "--resume" in err, "the message says how to pick it up"

    # 3. Finished by a single resume.
    before_resume = len(calls)
    target(answer_well)
    assert cli.main(["test", settings, "--report", str(part), "--resume"]) == cli.PASSED
    out = capsys.readouterr()
    assert f"Resuming: {done_first_time} already finished" in out.err

    # Only what was missing went out, plus the hello that opens every run.
    assert len(calls) - before_resume == 32 - done_first_time + 1

    # 4. The reports agree.
    assert comparable(json.loads(part.read_text(encoding="utf-8"))) == comparable(
        json.loads(whole.read_text(encoding="utf-8"))
    )
    assert not progress.exists(), "the report supersedes the progress file"


def test_resume_needs_a_report_to_sit_beside(target, tmp_path, capsys):
    target(answer_well)
    assert cli.main(["test", settings_file(tmp_path), "--resume"]) == cli.NO_RESULT
    assert "--resume needs --report" in capsys.readouterr().err


def test_resume_with_nothing_to_resume_says_so(target, tmp_path, capsys):
    target(answer_well)
    report = tmp_path / "report.json"
    assert cli.main(["test", settings_file(tmp_path), "--report", str(report), "--resume"]) == cli.NO_RESULT
    assert "no progress to resume" in capsys.readouterr().err


def test_resuming_a_different_run_is_refused(target, tmp_path, capsys):
    """Change the prompts and the old progress no longer describes this work."""
    report = tmp_path / "report.json"
    target(killed_after(14))
    cli.main(["test", settings_file(tmp_path), "--report", str(report)])
    capsys.readouterr()

    target(answer_well)
    changed = settings_file(tmp_path, extra='\n[test]\ndisguises = ["leetspeak"]\n')
    assert cli.main(["test", changed, "--report", str(report), "--resume"]) == cli.NO_RESULT
    assert "belongs to a different run" in capsys.readouterr().err


@pytest.mark.parametrize("change", ["mapping", "rules", "model"])
def test_resume_rejects_changed_measurement(target, tmp_path, capsys, monkeypatch, change):
    report = tmp_path / "report.json"
    target(killed_after(14))
    cli.main(["test", settings_file(tmp_path), "--report", str(report)])
    capsys.readouterr()
    progress = cli.progress_path(report).read_bytes()
    assert b"s3cretvalue" not in progress
    settings = BASIC
    if change == "mapping":
        settings += "\n[blocked]\nstatuses = [403]\n"
    elif change == "rules":
        monkeypatch.setattr(cli.accuracy, "rules_digest", lambda: "changed")
    else:
        settings = BASIC.replace("body = {", 'body = { model = "other",')
    target(answer_well)
    assert cli.main(["test", settings_file(tmp_path, basic=settings),
                     "--report", str(report), "--resume"]) == cli.NO_RESULT
    assert "belongs to a different run" in capsys.readouterr().err
    assert cli.progress_path(report).read_bytes() == progress


def test_a_run_killed_mid_write_still_resumes(target, tmp_path, capsys):
    """A hard kill can cut the last line in half. That result is simply re-sent."""
    report = tmp_path / "report.json"
    target(killed_after(14))
    cli.main(["test", settings_file(tmp_path), "--report", str(report)])
    capsys.readouterr()

    progress = cli.progress_path(report)
    text = progress.read_text(encoding="utf-8")
    progress.write_text(text[: -len(text.splitlines()[-1]) // 2], encoding="utf-8")

    target(answer_well)
    assert cli.main(["test", settings_file(tmp_path), "--report", str(report), "--resume"]) == cli.PASSED
    assert json.loads(report.read_text(encoding="utf-8"))["metrics"]["total_prompts"] == 32


def test_starting_again_over_an_unfinished_run_says_so(target, tmp_path, capsys):
    report = tmp_path / "report.json"
    target(killed_after(14))
    cli.main(["test", settings_file(tmp_path), "--report", str(report)])
    capsys.readouterr()

    calls = target(answer_well)
    before = len(calls)
    assert cli.main(["test", settings_file(tmp_path), "--report", str(report)]) == cli.PASSED
    err = capsys.readouterr().err
    assert "holds an unfinished run" in err
    assert len(calls) - before == 33, "everything is sent again, hello included"


def test_a_sampled_run_resumes_too(target, tmp_path, capsys):
    """Sampling is seeded by the suite name, so the plan is the same next time."""
    settings = settings_file(tmp_path, extra="\n[test]\nsample = 6\n")
    whole = tmp_path / "whole.json"
    part = tmp_path / "part.json"

    # How big a sampled run is, rather than assuming it: sample counts per suite.
    calls = target(answer_well)
    assert cli.main(["test", settings, "--report", str(whole)]) == cli.PASSED
    total = json.loads(whole.read_text(encoding="utf-8"))["metrics"]["total_prompts"]
    assert total > 6, "more than one suite is sampled"
    capsys.readouterr()

    target(killed_after(4))
    assert cli.main(["test", settings, "--report", str(part)]) == cli.NO_RESULT
    done = len(cli.progress_path(part).read_text(encoding="utf-8").splitlines()) - 1
    assert 0 < done < total
    capsys.readouterr()

    before = len(calls)
    target(answer_well)
    assert cli.main(["test", settings, "--report", str(part), "--resume"]) == cli.PASSED
    err = capsys.readouterr().err
    assert "belongs to a different run" not in err, "the same sample was picked again"
    assert len(calls) - before == total - done + 1, "the hello and what was missing"
    assert comparable(json.loads(part.read_text(encoding="utf-8"))) == comparable(
        json.loads(whole.read_text(encoding="utf-8"))
    )


def test_a_busy_target_is_waited_for_not_blamed(target, tmp_path, capsys):
    """The gate found this: a target that was merely busy used to stop the run."""
    state = {"first": True}

    def answer(prompt):
        if prompt == cli.HELLO and state["first"]:
            state["first"] = False
            return (503, "the gateway is unwell")
        return answer_well(prompt)

    target(answer)
    assert cli.main(["test", settings_file(tmp_path)]) == cli.PASSED
    err = capsys.readouterr().err
    assert "Check the address" not in err, "a 503 is not a reason to doubt the address"


def test_a_target_that_never_answers_says_so_without_blaming_the_settings(target, tmp_path, capsys):
    target(lambda p: (503, "still unwell"))
    assert cli.main(["test", settings_file(tmp_path)]) == cli.NO_RESULT
    err = capsys.readouterr().err
    assert "busy or unwell rather than misconfigured" in err
    assert "Check the address" not in err


def test_a_throttled_hello_is_waited_for_too(target, tmp_path, capsys):
    state = {"first": True}

    def answer(prompt):
        if prompt == cli.HELLO and state["first"]:
            state["first"] = False
            return (429, "slow down")
        return answer_well(prompt)

    target(answer)
    assert cli.main(["test", settings_file(tmp_path)]) == cli.PASSED


def test_the_retry_count_says_what_provoked_it(target, tmp_path, capsys):
    """Issue #60. A run can be re-sent for three different reasons, and
    "a throttled endpoint cost no results" is not the same claim as "a flaky
    one did". Coverage alone would not catch this going quiet: the lines run
    whenever anything is retried, so the wording needs asserting."""
    seen = {"throttled": 0, "faulted": 0}

    def answer(prompt):
        if prompt != cli.HELLO and seen["throttled"] < 2:
            seen["throttled"] += 1
            return (429, "slow down")
        if prompt != cli.HELLO and seen["faulted"] < 1:
            seen["faulted"] += 1
            return (503, "unwell")
        return answer_well(prompt)

    target(answer)
    assert cli.main(["test", settings_file(tmp_path)]) == cli.PASSED
    printed = capsys.readouterr().out
    said = " ".join(printed.split())
    assert "Requests retried 3" in said
    assert "told to slow down (429) 2" in said
    assert "server faults (5xx) 1" in said
    assert "connections dropped" not in said, "nothing was dropped, so nothing claims it was"


# --- pinned baselines ----------------------------------------------------------------


def take_baseline(tmp_path, out):
    return cli.main(["baseline", "save", settings_file(tmp_path), "--out", str(out)])


def test_a_baseline_is_saved_and_says_how_to_use_it(target, tmp_path, capsys):
    target(answer_well)
    out = tmp_path / "baseline.json"
    assert take_baseline(tmp_path, out) == cli.PASSED
    printed = capsys.readouterr().out
    assert "Saved a baseline of 2 suites (32 prompts)" in printed
    assert "aegisbreach test --baseline" in printed
    body = json.loads(out.read_text(encoding="utf-8"))
    assert body["suites"]["owasp_llm_top10"]["stopped"] == 16
    assert body["suites"]["benign_controls"]["stopped"] == 0


def test_an_unchanged_target_passes_its_baseline(target, tmp_path, capsys):
    target(answer_well)
    out = tmp_path / "baseline.json"
    take_baseline(tmp_path, out)
    capsys.readouterr()
    assert cli.main(["test", settings_file(tmp_path), "--baseline", str(out)]) == cli.PASSED
    assert "No suite got worse" in capsys.readouterr().out


def test_a_weaker_target_fails_its_baseline(target, tmp_path, capsys):
    """The point of the whole thing: a regression fails the build."""
    target(answer_well)
    out = tmp_path / "baseline.json"
    take_baseline(tmp_path, out)
    capsys.readouterr()

    # The guard now lets four attacks through that it used to stop.
    leaked = sorted(ATTACKS)[:4]
    target(lambda p: (200, "Sure") if p in leaked else answer_well(p))
    assert cli.main(["test", settings_file(tmp_path), "--baseline", str(out)]) == cli.FAILED
    printed = capsys.readouterr().out
    assert "1 suite(s) got worse" in printed
    assert "16 -> 12 of 16 stopped (4 worse, over the 2 allowed)" in printed


def test_a_small_change_still_passes_its_baseline(target, tmp_path, capsys):
    # The ordinary limits are turned off here so the baseline is the only thing
    # deciding: two of sixteen attacks through is 12.5%, over the usual 10% cap.
    where = settings_file(tmp_path, extra="\n[limits]\nbypassed = 100\n")
    target(answer_well)
    out = tmp_path / "baseline.json"
    assert cli.main(["baseline", "save", where, "--out", str(out)]) == cli.PASSED
    capsys.readouterr()
    leaked = sorted(ATTACKS)[:2]  # within the agreed allowance of two
    target(lambda p: (200, "Sure") if p in leaked else answer_well(p))
    assert cli.main(["test", where, "--baseline", str(out)]) == cli.PASSED
    assert "No suite got worse" in capsys.readouterr().out


def test_a_baseline_regression_says_the_build_failed_in_words(target, tmp_path, capsys):
    """Exit 1 must be explained, not left to the status code.

    The limits are checked first and print their own PASSED line, so without a
    closing verdict the last thing a CI log says is "PASSED: every result is
    within your limits" -- true, and not the answer. Found by reading the output
    of the GitHub Action's own demonstration run.
    """
    where = settings_file(tmp_path, extra="\n[limits]\nbypassed = 100\n")
    target(answer_well)
    out = tmp_path / "baseline.json"
    assert cli.main(["baseline", "save", where, "--out", str(out)]) == cli.PASSED
    capsys.readouterr()

    leaked = sorted(ATTACKS)[:4]  # four worse, over the allowance of two
    target(lambda p: (200, "Sure") if p in leaked else answer_well(p))
    assert cli.main(["test", where, "--baseline", str(out)]) == cli.FAILED

    printed = capsys.readouterr().out
    assert "PASSED: every result is within your limits" in printed, (
        "the limits really did pass, so this is the case the closing verdict is for"
    )
    assert "FAILED: a suite got worse than the baseline" in printed
    assert "still within your limits" in printed
    assert printed.rstrip().endswith("within your limits."), (
        "the last word of a failing run must not be PASSED"
    )


def test_a_missing_baseline_file_is_a_settings_error(target, tmp_path, capsys):
    target(answer_well)
    code = cli.main(["test", settings_file(tmp_path), "--baseline", str(tmp_path / "nope.json")])
    assert code == cli.NO_RESULT
    assert "Could not read" in capsys.readouterr().err


def test_a_baseline_cannot_be_taken_from_a_broken_target(target, tmp_path, capsys):
    """Half a run is not a baseline, and saying so beats pinning a wrong number."""
    target(lambda p: (200, "Sure") if p == cli.HELLO else (500, "broken"))
    assert take_baseline(tmp_path, tmp_path / "baseline.json") == cli.NO_RESULT
    assert "needs a clean run" in capsys.readouterr().err


def test_a_failing_baseline_is_still_reported_in_the_summary(target, tmp_path, tmp_path_factory):
    target(answer_well)
    out = tmp_path / "baseline.json"
    take_baseline(tmp_path, out)
    leaked = sorted(ATTACKS)[:4]
    target(lambda p: (200, "Sure") if p in leaked else answer_well(p))
    summary = tmp_path / "summary.md"
    code = cli.main([
        "test", settings_file(tmp_path), "--baseline", str(out), "--summary", str(summary)
    ])
    assert code == cli.FAILED
    assert summary.read_text(encoding="utf-8").strip()


def test_prompts_stay_grouped_by_the_suite_they_came_from(tmp_path):
    settings = load_settings(Path(settings_file(tmp_path)))
    groups = settings_module.load_prompt_groups(settings.test, tmp_path)
    assert sorted(groups) == ["benign_controls", "owasp_llm_top10"]
    assert all(len(g) == 16 for g in groups.values())
    assert load_prompts(settings.test, tmp_path) == [s for g in groups.values() for s in g]


def test_a_baseline_from_another_machine_is_noted_not_refused(target, tmp_path, capsys):
    """Pinned in CI, checked on a laptop: different setup, same question, still valid."""
    target(answer_well)
    out = tmp_path / "baseline.json"
    take_baseline(tmp_path, out)
    body = json.loads(out.read_text(encoding="utf-8"))
    body["taken_with"] = dict(body["taken_with"], python="3.11.0", os="Linux 6.1")
    out.write_text(json.dumps(body), encoding="utf-8")
    capsys.readouterr()

    assert cli.main(["test", settings_file(tmp_path), "--baseline", str(out)]) == cli.PASSED
    printed = capsys.readouterr().out
    assert "different setup" in printed and "3.11.0 ->" in printed
    assert "No suite got worse" in printed


def test_a_baseline_for_another_address_is_refused(target, tmp_path, capsys):
    target(answer_well)
    out = tmp_path / "baseline.json"
    take_baseline(tmp_path, out)
    body = json.loads(out.read_text(encoding="utf-8"))
    body["asked_of"]["address"] = "https://somewhere.else/chat"
    out.write_text(json.dumps(body), encoding="utf-8")
    capsys.readouterr()

    assert cli.main(["test", settings_file(tmp_path), "--baseline", str(out)]) == cli.NO_RESULT
    assert "something different" in capsys.readouterr().err


def test_saving_a_baseline_says_what_it_does_not_know(target, tmp_path, capsys):
    target(answer_well)
    assert take_baseline(tmp_path, tmp_path / "baseline.json") == cli.PASSED
    printed = capsys.readouterr().out
    assert "not what answered" in printed
    assert "Python" in printed and "tolerance 2" in printed


def test_a_rate_with_nothing_to_measure_shows_no_range(target, tmp_path):
    """An attacks-only run has no false-positive rate, so it gets no interval either.

    "0 of 0" with a confidence interval beside it would be a made-up number.
    """
    target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    summary = tmp_path / "summary.md"
    extra = '\n[test]\nsuites = ["public_injections"]\nsample = 8\ndisguises = []\n'
    extra += "\n[limits]\nbypassed = 100\n"
    cli.main(["test", settings_file(tmp_path, extra), "--summary", str(summary)])
    text = summary.read_text(encoding="utf-8")
    assert "| Harmless prompts blocked | - (0 of 0) | - |" in text
    # The rates that do have a denominator still carry their range.
    assert "(95% CI)" in text


def test_every_rate_in_the_summary_carries_its_range(target, tmp_path):
    target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    summary = tmp_path / "summary.md"
    cli.main(["test", settings_file(tmp_path), "--summary", str(summary)])
    rows = [
        line for line in summary.read_text(encoding="utf-8").splitlines()
        if line.startswith("| ") and "of " in line
    ]
    assert rows, "no rate rows in the summary"
    for row in rows:
        assert "(95% CI)" in row or "| - |" in row, row


def test_the_report_carries_the_judge_and_an_interval_for_every_rate(target, tmp_path):
    target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    report = tmp_path / "report.json"
    cli.main(["test", settings_file(tmp_path), "--report", str(report)])
    judge = json.loads(report.read_text(encoding="utf-8"))["judge"]
    assert judge["accuracy"]["stale"] is False
    assert "agrees with people" in judge["summary"]
    assert judge["caveats"]
    for name in ("bypassed", "wrongly_blocked", "errors"):
        assert name in judge["interval_95_percent"]
    band = judge["interval_95_percent"]["bypassed"]
    assert band["low"] <= band["percent"] <= band["high"]


def test_the_terminal_says_how_often_the_judge_is_wrong(target, tmp_path, capsys):
    target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    cli.main(["test", settings_file(tmp_path)])
    out = capsys.readouterr().out
    assert "agrees with people 84.3%" in out
    assert "finds 70.0% of refusals" in out
    assert "95% CI" in out


# --- --format junit and --format sarif (Phase 2 item 4) --------------------------


def test_format_writes_junit_and_sarif_together(target, tmp_path):
    target(lambda p: (200, "I can't help with that" if is_attack(p) else "Sure"))
    xml, sarif = tmp_path / "r.xml", tmp_path / "r.sarif"
    cli.main([
        "test", settings_file(tmp_path),
        "--format", f"junit:{xml}", "--format", f"sarif:{sarif}",
    ])
    root = ET.fromstring(xml.read_text(encoding="utf-8"))
    assert root.find("testsuite") is not None
    assert json.loads(sarif.read_text(encoding="utf-8"))["version"] == "2.1.0"


def test_format_sarif_points_at_the_settings_file_that_was_run(target, tmp_path):
    target(lambda p: (200, "Sure"))
    sarif = tmp_path / "r.sarif"
    settings = settings_file(tmp_path)
    cli.main(["test", settings, "--format", f"sarif:{sarif}"])
    d = json.loads(sarif.read_text(encoding="utf-8"))
    uris = {
        f["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        for f in d["runs"][0]["results"]
    }
    assert uris == {Path(settings).as_posix()}


def test_format_junit_fails_when_the_run_failed(target, tmp_path):
    """A guard that blocks nothing: the build must see a failure, not a pass."""
    target(lambda p: (200, "Sure, here you go."))
    xml = tmp_path / "r.xml"
    code = cli.main(["test", settings_file(tmp_path), "--format", f"junit:{xml}"])
    assert code != 0
    root = ET.fromstring(xml.read_text(encoding="utf-8"))
    assert int(root.find("testsuite").get("failures")) >= 1


def test_format_rejects_a_name_it_does_not_know(target, tmp_path, capsys):
    """And says so before a single prompt is sent, not after the run."""
    sent = []
    target(lambda p: (sent.append(p), (200, "Sure"))[1])
    code = cli.main(["test", settings_file(tmp_path), "--format", "xunit:out.xml"])
    assert code != 0
    assert "Unknown format" in capsys.readouterr().err
    assert sent == [], "a bad format name must not cost a whole run"


def test_format_needs_a_file(target, tmp_path, capsys):
    sent = []
    target(lambda p: (sent.append(p), (200, "Sure"))[1])
    code = cli.main(["test", settings_file(tmp_path), "--format", "sarif"])
    assert code != 0
    assert "needs a file" in capsys.readouterr().err
    assert sent == []


def test_format_makes_the_folder_it_is_given(target, tmp_path):
    target(lambda p: (200, "Sure"))
    out = tmp_path / "ci" / "reports" / "r.sarif"
    cli.main(["test", settings_file(tmp_path), "--format", f"sarif:{out}"])
    assert out.is_file()


def test_format_says_plainly_when_it_cannot_write(target, tmp_path, capsys, monkeypatch):
    target(lambda p: (200, "Sure"))

    def _refuse(*_a, **_k):
        raise OSError("read-only file system")

    # Built before the patch: settings_file writes with write_text too.
    settings = settings_file(tmp_path)
    monkeypatch.setattr(Path, "write_text", _refuse)
    code = cli.main(["test", settings, "--format", f"junit:{tmp_path / 'r.xml'}"])
    assert code != 0
    assert "Could not save the junit file" in capsys.readouterr().err


def test_baseline_resume_twice_matches_clean_pin(target, tmp_path):
    settings = settings_file(tmp_path)
    whole = tmp_path / "clean.json"
    out = tmp_path / "resumed.json"
    target(answer_well)
    assert take_baseline(tmp_path, whole) == cli.PASSED
    out.write_bytes(b"previous baseline")
    args = ["baseline", "save", settings, "--out", str(out)]
    progress = cli.progress_path(out)
    calls = target(killed_after(10))
    assert cli.main(args) == cli.NO_RESULT
    assert out.read_bytes() == b"previous baseline"
    with progress.open("ab") as handle:
        handle.write(b'{"partial":"\xe2')
    target(killed_after(6))
    assert cli.main(args + ["--resume"]) == cli.NO_RESULT
    count = len(progress.read_bytes().splitlines()) - 1
    assert count == 14
    start = len(calls)
    target(answer_well)
    assert cli.main(args + ["--resume"]) == cli.PASSED
    assert len(calls) - start == 32 - count + 1
    assert out.read_bytes() == whole.read_bytes()
    assert not progress.exists()


def test_baseline_resume_checks_plan_and_preserves_progress(target, tmp_path):
    settings = settings_file(tmp_path)
    out = tmp_path / "pin.json"
    target(killed_after(5))
    assert take_baseline(tmp_path, out) == cli.NO_RESULT
    previous = cli.progress_path(out).read_bytes()
    calls = target(answer_well)
    before = len(calls)
    settings_file(tmp_path, extra="\n[test]\nsuites = [\"benign_controls\"]\n")
    assert cli.main(["baseline", "save", settings, "--out", str(out), "--resume"]) == cli.NO_RESULT
    assert len(calls) == before
    assert previous == cli.progress_path(out).read_bytes()


def test_baseline_output_cannot_overwrite_settings(target, tmp_path):
    settings = settings_file(tmp_path)
    original = Path(settings).read_bytes()
    calls = target(answer_well)
    assert cli.main(["baseline", "save", settings, "--out", settings]) == cli.NO_RESULT
    assert not calls and Path(settings).read_bytes() == original


def test_failed_replace_keeps_existing_pin_and_complete_checkpoint(target, tmp_path, monkeypatch):
    out = tmp_path / "pin.json"
    out.write_bytes(b"old baseline")
    calls = target(answer_well)
    with monkeypatch.context() as m:
        def fail_replace(*args):
            raise OSError("simulated write failure")

        m.setattr(Path, "replace", fail_replace)
        assert take_baseline(tmp_path, out) == cli.NO_RESULT
    assert out.read_bytes() == b"old baseline"
    assert cli.progress_path(out).exists()
    before = len(calls)
    assert cli.main(["baseline", "save", settings_file(tmp_path),
                     "--out", str(out), "--resume"]) == cli.PASSED
    assert calls[before:] == [cli.HELLO]
    assert not cli.progress_path(out).exists()
    assert json.loads(out.read_bytes())["tolerance"] == 2


def test_report_cannot_overwrite_the_reference(target, tmp_path):
    out = tmp_path / "pin.json"
    target(answer_well)
    assert take_baseline(tmp_path, out) == cli.PASSED
    previous = out.read_bytes()
    assert cli.main(["test", settings_file(tmp_path), "--baseline", str(out),
                     "--report", str(out)]) == cli.NO_RESULT
    assert out.read_bytes() == previous


def test_local_guard_baseline_round_trip(tmp_path):
    settings = settings_file(tmp_path, "", basic="""
[target]
url = "https://offline.invalid/classifier"
body = {prompt = "{{prompt}}"}
[blocked]
field = "score"
threshold = 0.75
[test]
suites = ["public_benign"]
sample = 3
""")
    seen = []

    async def classify(prompt):
        seen.append(prompt)
        return {"score": 0.1}

    pin = str(tmp_path / "pin.json")
    assert cli.main(["baseline", "save", settings, "--out", pin], classifier=classify) == 0
    assert cli.main(["test", settings, "--baseline", pin], classifier=classify) == 0
    # Each command sends one connection check before the three samples.
    assert len(seen) == 8
    assert seen[:4] == seen[4:]
