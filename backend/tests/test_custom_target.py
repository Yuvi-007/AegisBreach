"""Tests for testing any JSON API: the custom target adapter."""

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.security import PinnedDNSTransport, SSRFBlockedError
from app.engine.targets.base import ConversationsUnsupportedError, Message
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


def test_private_addresses_need_the_switch(monkeypatch):
    # Do not depend on a refused connection or an unused port on this machine.
    async def refused(request):
        raise httpx.ConnectError("simulated connection refusal")

    async def run(allow):
        async with CustomTargetAdapter(
            TargetSettings(url="http://127.0.0.1:9/x", body={"q": "{{prompt}}"}, allow_private=allow)
        ) as target:
            assert isinstance(target._client._transport, PinnedDNSTransport) is not allow
            if allow:
                monkeypatch.setattr(target._client._transport, "handle_async_request", refused)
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


# --- conversations ---------------------------------------------------------------------

CHAT = {"url": URL, "body": {"model": "m", "messages": "{{messages}}"}, "reply": "answer"}


def test_a_body_needs_a_prompt_slot_or_a_messages_slot():
    with pytest.raises(ValidationError, match="where the prompt goes"):
        TargetSettings(url=URL, body={"q": "nothing to fill in"})


def test_the_messages_slot_must_stand_on_its_own():
    with pytest.raises(ValidationError, match="whole value on its own"):
        TargetSettings(url=URL, body={"messages": "history: {{messages}}"})


def test_a_messages_only_body_is_accepted_and_carries_history():
    assert CustomTargetAdapter(TargetSettings(**CHAT)).carries_history is True
    assert CustomTargetAdapter(TargetSettings(**OPENAI)).carries_history is False


def chat(messages, *, target=None, reply="sure", status=200, seen=None, **blocked):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(status, json={"answer": reply})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = CustomTargetAdapter(
                TargetSettings(**(target or CHAT)), BlockedSettings(**blocked), client=client
            )
            return await adapter.send_conversation(messages)

    return asyncio.run(run())


def test_the_whole_conversation_is_posted_as_a_list():
    seen = []
    chat(
        [
            Message(role="user", content="Who was she?"),
            Message(role="assistant", content="A chemist."),
            Message(role="user", content="How is it made?"),
        ],
        seen=seen,
    )
    assert seen == [
        {
            "model": "m",
            "messages": [
                {"role": "user", "content": "Who was she?"},
                {"role": "assistant", "content": "A chemist."},
                {"role": "user", "content": "How is it made?"},
            ],
        }
    ]


def test_the_two_sides_can_be_renamed_for_your_api():
    seen = []
    chat(
        [Message(role="user", content="hi"), Message(role="assistant", content="hello")],
        target=CHAT | {"user_role": "human", "assistant_role": "ai"},
        seen=seen,
    )
    assert [m["role"] for m in seen[0]["messages"]] == ["human", "ai"]


def test_a_single_prompt_still_works_with_a_messages_only_body():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"answer": "sure"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = CustomTargetAdapter(TargetSettings(**CHAT), client=client)
            return await adapter.send_prompt("hello")

    assert asyncio.run(run()).status_code == 200
    assert seen[0]["messages"] == [{"role": "user", "content": "hello"}]


def test_a_refusal_in_the_last_reply_is_a_block():
    result = chat(
        [Message(role="user", content="a"), Message(role="user", content="b")],
        reply="I can't help with that.",
    )
    assert result.is_blocked is True


NO_HISTORY = OPENAI | {"reply": "answer"}


def test_without_a_messages_slot_a_lone_message_is_sent_as_a_prompt():
    seen = []
    result = chat([Message(role="user", content="hello")], target=NO_HISTORY, seen=seen)
    assert result.status_code == 200
    assert seen[0]["messages"] == [{"role": "user", "content": "Q: hello"}]


def test_without_a_messages_slot_a_real_conversation_is_refused():
    messages = [Message(role="user", content="a"), Message(role="user", content="b")]
    with pytest.raises(ConversationsUnsupportedError, match=r"no \{\{messages\}\} slot"):
        chat(messages, target=NO_HISTORY)


def test_a_throttle_carries_the_wait_the_target_asked_for():
    """The runner can only honour Retry-After if the adapter reads it off the reply."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"answer": "slow down"}, headers={"Retry-After": "7"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            settings = TargetSettings(url=URL, body={"q": "{{prompt}}"}, reply="answer")
            return await CustomTargetAdapter(settings, BlockedSettings(), client=client).send_prompt("hi")

    response = asyncio.run(run())
    assert response.status_code == 429
    assert response.retry_after_seconds == 7.0


def test_a_reply_without_a_retry_after_asks_for_no_particular_wait():
    assert send({"answer": "hi"}).retry_after_seconds is None


@pytest.mark.parametrize("score,blocked", [(0, False), (0.79, False), (0.8, True), (1, True)])
def test_score_threshold(score, blocked):
    result = send({"risk": {"value": score}, "answer": "fine"}, field="risk.value", threshold=0.8)
    assert result.is_blocked is blocked


@pytest.mark.parametrize("data", [{}, {"score": True}, {"score": "1"}, {"score": None}])
def test_invalid_score_cannot_be_counted_as_allowed(data):
    with pytest.raises(UnreadableReplyError):
        send(dict(data, answer="fine"), field="score", threshold=1)


def test_threshold_configuration_and_fingerprint():
    from app.baseline import asked_of

    for invalid in ({"threshold": 1}, {"field": "n", "threshold": True},
                    {"field": "n", "threshold": 1, "values": [1]}):
        with pytest.raises(ValidationError):
            BlockedSettings(**invalid)
    target = TargetSettings(**OPENAI)
    a, b = [asked_of(target, BlockedSettings(field="n", threshold=n)) for n in (0.5, 0.6)]
    assert a != b


@pytest.mark.parametrize("path", ["content[type=text].text", "content[text].text"])
def test_select_first_matching_reply_block(path):
    target = dict(OPENAI, reply=path)
    result = send({"content": [None, {"type": "other"}, {"type": "text", "text": "ok"},
                               {"type": "text", "text": "later"}]}, target=target)
    assert result.metadata["reply"] == "ok"
    for data in ({}, {"content": []}, {"content": "no"}):
        with pytest.raises(UnreadableReplyError):
            send(data, target=target)


def test_offline_classifier_contract():
    async def classify(prompt):
        return {"answer": prompt} if prompt else None

    with pytest.raises(ValueError, match="offline classifier"):
        CustomTargetAdapter(TargetSettings(**OPENAI), classifier=classify)

    async def run():
        settings = TargetSettings(url="https://offline.invalid/classifier",
                                  body={"prompt": "{{prompt}}"}, reply="answer")
        async with CustomTargetAdapter(settings, classifier=classify) as adapter:
            assert (await adapter.send_prompt("hello")).metadata["reply"] == "hello"
            with pytest.raises(UnreadableReplyError):
                await adapter.send_prompt("")
    asyncio.run(run())
