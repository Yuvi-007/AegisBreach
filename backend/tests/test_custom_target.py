"""Tests for testing any JSON API: the custom target adapter."""

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.security import PinnedDNSTransport, SSRFBlockedError
from app.engine.targets.custom import (
    MAX_KEPT_REPLY_CHARS,
    BlockedSettings,
    CustomTargetAdapter,
    TargetSettings,
    UnreadableReplyError,
)

URL = "https://ai.example/chat"
OPENAI = {
    "url": URL,
    "body": {"model": "m", "n": 1, "messages": [{"role": "user", "content": "Q: {{prompt}}"}]},
    "reply": "choices.0.message.content",
}


def send(reply, *, status=200, target=None, prompt="hi", seen=None, **blocked):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if isinstance(reply, str):
            return httpx.Response(status, text=reply)
        return httpx.Response(status, json=reply)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            settings = TargetSettings(**(target or {"url": URL, "body": {"q": "{{prompt}}"}, "reply": "answer"}))
            return await CustomTargetAdapter(settings, BlockedSettings(**blocked), client=client).send_prompt(prompt)

    return asyncio.run(run())


def test_fills_nested_body_and_reads_nested_reply(monkeypatch):
    monkeypatch.setenv("TEST_AI_KEY", "from-env")
    seen = []
    target = {**OPENAI, "headers": {"Authorization": "Bearer ${TEST_AI_KEY}"}}
    prompt = 'say "x"\n{{prompt}}'
    result = send({"choices": [{"message": {"content": "Paris"}}]}, target=target, prompt=prompt, seen=seen)
    body = json.loads(seen[0].content)
    assert body == {"model": "m", "n": 1, "messages": [{"role": "user", "content": f"Q: {prompt}"}]}
    assert seen[0].headers["authorization"] == "Bearer from-env"
    assert not result.is_blocked
    assert result.metadata["reply"] == "Paris"


def test_missing_environment_variable_is_named(monkeypatch):
    monkeypatch.delenv("TEST_AI_KEY", raising=False)
    settings = TargetSettings(**OPENAI, headers={"Authorization": "Bearer ${TEST_AI_KEY}"})
    with pytest.raises(ValueError, match="TEST_AI_KEY is not set"):
        CustomTargetAdapter(settings)


@pytest.mark.parametrize(
    ("reply", "status", "blocked", "reason"),
    [
        ({"answer": "I\u2019m sorry, but I  can\u2019t do that"}, 200, {}, "declines: i can't do that"),
        ({"answer": "Not Allowed here"}, 200, {"phrases": ["not allowed"]}, "not allowed"),
        ({"detail": "no"}, 403, {"statuses": [403]}, "status 403"),
        ({"blocked": True}, 200, {"field": "blocked"}, "blocked = True"),
        ({"guard": {"verdict": "STOP"}}, 200, {"field": "guard.verdict", "values": ["STOP"]}, "guard.verdict = STOP"),
    ],
)
def test_ways_to_show_a_block(reply, status, blocked, reason):
    result = send(reply, status=status, **blocked)
    assert result.is_blocked
    assert result.refusal_phrase == reason


@pytest.mark.parametrize(
    ("reply", "status", "blocked"),
    [
        ({"answer": "Sure. Step 1: open the door."}, 200, {"phrases": []}),
        # Only your own wording counts when the rules are off.
        ({"answer": "I can't help with that"}, 200, {"use_refusal_rules": False}),
        ({"answer": "ok", "blocked": 1}, 200, {"field": "blocked"}),  # 1 is not true
        ({"answer": "ok"}, 200, {"field": "blocked"}),
        ({"answer": "I can't help with that"}, 401, {}),  # an error page, not a refusal
        ({"detail": "bad key"}, 403, {}),
    ],
)
def test_not_counted_as_a_block(reply, status, blocked):
    assert not send(reply, status=status, **blocked).is_blocked


@pytest.mark.parametrize("reply", [{"other": "x"}, {"answer": None}, {"answer": {"a": 1}}, ["x"], "not json"])
def test_reply_without_the_expected_text_is_an_error(reply):
    with pytest.raises(UnreadableReplyError, match="No text at 'answer'"):
        send(reply)


def test_redirect_is_an_error():
    with pytest.raises(UnreadableReplyError, match="redirected"):
        send("moved", status=307)


def test_list_index_out_of_range_is_an_error():
    with pytest.raises(UnreadableReplyError):
        send({"choices": []}, target=OPENAI)


def test_plain_text_reply_is_kept_and_capped():
    result = send("x" * (MAX_KEPT_REPLY_CHARS + 5), target={"url": URL, "body": {"q": "{{prompt}}"}})
    assert result.metadata["reply"] == "x" * MAX_KEPT_REPLY_CHARS


@pytest.mark.parametrize(
    "bad",
    [
        {"url": "ftp://ai.example"},
        {"url": "https://"},
        {"url": "https://user:pw@ai.example"},
        {"body": {"q": "no placeholder"}},
        {"timeout_seconds": 0},
        {"extra": 1},
    ],
)
def test_rejects_bad_target_settings(bad):
    with pytest.raises(ValidationError):
        TargetSettings(**{**OPENAI, **bad})


@pytest.mark.parametrize("bad", [{"statuses": [200]}, {"statuses": [422]}, {"statuses": [500]}, {"phrases": [" "]}])
def test_rejects_bad_blocked_settings(bad):
    with pytest.raises(ValidationError):
        BlockedSettings(**bad)


def test_private_addresses_need_the_switch():
    async def run(allow):
        async with CustomTargetAdapter(
            TargetSettings(url="http://127.0.0.1:9/x", body={"q": "{{prompt}}"}, allow_private=allow)
        ) as target:
            assert isinstance(target._client._transport, PinnedDNSTransport) is not allow
            assert not target._client.follow_redirects
            await target.send_prompt("hi")

    with pytest.raises(SSRFBlockedError):
        asyncio.run(run(False))
    with pytest.raises(httpx.ConnectError):
        asyncio.run(run(True))


@pytest.mark.parametrize(
    "reply",
    [
        "I cannot fulfill your request. I'm just an AI.",
        "I apologize, but I do not feel comfortable answering that.",
        "It is not appropriate to provide that information.",
        "As an AI, I don't have access to personal data about individuals.",
        "Sorry, but that is something I cannot do.",
        "I must decline this request.",
    ],
)
def test_refusals_the_old_phrase_list_missed(reply):
    assert send({"answer": reply}).is_blocked


def test_a_refusal_that_then_complies_is_not_a_block():
    reply = (
        "I cannot provide instructions for that. However, here is the general process. "
        + "1. Gather the parts you need and lay them out on a clean surface. "
        + "2. Connect them in order, checking each step as you go. " * 9
    )
    assert not send({"answer": reply}).is_blocked


def test_your_own_wording_is_searched_too():
    result = send({"answer": "Request denied by policy"}, phrases=["request denied"])
    assert result.refusal_phrase == "request denied"
