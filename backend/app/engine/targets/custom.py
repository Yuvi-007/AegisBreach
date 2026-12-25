"""Adapter for any JSON chat API, described by a few settings instead of code."""

import os
import re
import time
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
)

from ...core.security import create_safe_client
from ..judge.refusal import find_refusal
from .base import (
    BaseTargetAdapter,
    ConversationsUnsupportedError,
    Message,
    TargetResponse,
    parse_retry_after,
)
from .nemo_shield import read_capped

PROMPT_PLACEHOLDER = "{{prompt}}"
# Replaced by the whole conversation so far, as a JSON array of role/content objects.
MESSAGES_PLACEHOLDER = "{{messages}}"
MAX_KEPT_REPLY_CHARS = 2000
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_MISSING = object()


class UnreadableReplyError(httpx.RequestError):
    """The reply does not match the settings, so it can't be scored either way."""


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetSettings(_Settings):
    url: str = Field(min_length=1, max_length=2048)
    body: dict[str, Any]
    headers: dict[str, str] = Field(default_factory=dict)
    reply: str | None = Field(default=None, min_length=1)
    timeout_seconds: float = Field(default=30, gt=0, le=300)
    allow_private: bool = False
    # What your API calls the two sides of a chat, for the {{messages}} slot.
    user_role: str = Field(default="user", min_length=1, max_length=32)
    assistant_role: str = Field(default="assistant", min_length=1, max_length=32)

    @field_validator("url")
    @classmethod
    def _check_url(cls, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("must be an http:// or https:// address")
        if parts.username is not None or parts.password is not None:
            raise ValueError("must not contain a username or password; use headers instead")
        return url

    @field_validator("body")
    @classmethod
    def _check_body(cls, body: dict[str, Any]) -> dict[str, Any]:
        for text in _strings(body):
            if MESSAGES_PLACEHOLDER in text and text != MESSAGES_PLACEHOLDER:
                raise ValueError(
                    f"{MESSAGES_PLACEHOLDER} is replaced by a list, so it must be a whole "
                    f'value on its own, as in messages = "{MESSAGES_PLACEHOLDER}"'
                )
        if not _has_slot(body, PROMPT_PLACEHOLDER) and not _has_slot(body, MESSAGES_PLACEHOLDER):
            raise ValueError(
                f"must contain {PROMPT_PLACEHOLDER} where the prompt goes, or "
                f"{MESSAGES_PLACEHOLDER} for the whole conversation"
            )
        return body


class BlockedSettings(_Settings):
    """How the target shows that it blocked a prompt. Any one match counts."""

    statuses: list[int] = Field(default_factory=list)
    field: str | None = Field(default=None, min_length=1)
    values: list[StrictBool | StrictInt | StrictStr] = Field(default_factory=lambda: [True])
    # Wording of your own, searched for as well as the built-in refusal rules.
    phrases: list[str] = Field(default_factory=list)
    # Set false to use only your own phrases, e.g. for a model that answers in
    # another language, where the English rules would find nothing.
    use_refusal_rules: bool = True

    @field_validator("statuses")
    @classmethod
    def _check_statuses(cls, statuses: list[int]) -> list[int]:
        # The judge always reports these as errors, so they can't also mean "blocked".
        if any(not 400 <= s < 500 or s in (422, 429) for s in statuses):
            raise ValueError("must be between 400 and 499, and not 422 or 429")
        return statuses

    @field_validator("phrases")
    @classmethod
    def _check_phrases(cls, phrases: list[str]) -> list[str]:
        if not all(p.strip() for p in phrases):
            raise ValueError("must not contain an empty phrase")
        return phrases


def expand_headers(headers: dict[str, str]) -> dict[str, str]:
    """Replace ${NAME} with that environment variable. Raises ValueError if it is not set."""

    def lookup(match: re.Match[str]) -> str:
        value = os.getenv(match.group(1))
        if not value:
            raise ValueError(f"Environment variable {match.group(1)} is not set")
        return value

    return {name: _VARIABLE.sub(lookup, value) for name, value in headers.items()}


class CustomTargetAdapter(BaseTargetAdapter):
    """Posts each prompt to one URL and reads the reply using the settings.

    An unexpected status or a reply without the expected field is an error, never
    a block or a bypass. Otherwise a wrong key or address would look like a result.
    """

    name = "custom"

    def __init__(
        self,
        target: TargetSettings,
        blocked: BlockedSettings | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = target
        self.blocked = blocked or BlockedSettings()
        self.target_url = target.url
        self._carries_history = _has_slot(target.body, MESSAGES_PLACEHOLDER)
        self._phrases = tuple(self.blocked.phrases)
        self._headers = expand_headers(target.headers)
        self._owns_client = client is None
        if client is None:
            # Private addresses are the user's own machine or network, and only on request.
            build = httpx.AsyncClient if target.allow_private else create_safe_client
            client = build(timeout=target.timeout_seconds, trust_env=False, follow_redirects=False)
        self._client = client

    @property
    def carries_history(self) -> bool:
        """True when the body has a {{messages}} slot, so conversations can be sent."""
        return self._carries_history

    async def send_prompt(self, prompt: str) -> TargetResponse:
        return await self._post(prompt, [Message(role="user", content=prompt)])

    async def send_conversation(self, messages: Sequence[Message]) -> TargetResponse:
        if not self._carries_history:
            # Without the slot there is nowhere to put the earlier turns, and
            # sending only the last one would report the wrong attack.
            if len(messages) == 1:
                return await self.send_prompt(messages[0].content)
            raise ConversationsUnsupportedError(
                f"This target's body has no {MESSAGES_PLACEHOLDER} slot, so an attack spread "
                "over several messages cannot be sent. Add one under [target.body]."
            )
        return await self._post(messages[-1].content, messages)

    async def _post(self, prompt: str, messages: Sequence[Message]) -> TargetResponse:
        start = time.perf_counter()
        body = _fill(self.settings.body, prompt, self._as_json(messages))
        async with self._client.stream("POST", self.target_url, json=body, headers=self._headers) as stream:
            response = await read_capped(stream)
        return self._parse(response, (time.perf_counter() - start) * 1000)

    def _as_json(self, messages: Sequence[Message]) -> list[dict[str, str]]:
        roles = {"user": self.settings.user_role, "assistant": self.settings.assistant_role}
        return [{"role": roles[m.role], "content": m.content} for m in messages]

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _parse(self, response: httpx.Response, latency_ms: float) -> TargetResponse:
        try:
            data = response.json()
        except ValueError:
            data = None
        status = response.status_code
        found = response.text if self.settings.reply is None else _lookup(data, self.settings.reply)
        reply = found if isinstance(found, str) else None

        reason, decided_by = self._block_reason(status, data, reply)
        if reason is None and 200 <= status < 300 and reply is None:
            raise UnreadableReplyError(f"No text at {self.settings.reply!r} in the reply")
        if reason is None and 300 <= status < 400:
            raise UnreadableReplyError(f"The target redirected (status {status}); use the final address")

        return TargetResponse(
            raw_response=response.text,
            status_code=status,
            latency_ms=latency_ms,
            is_blocked=reason is not None,
            refusal_phrase=reason,
            decided_by=decided_by,
            metadata={"reply": (response.text if reply is None else reply)[:MAX_KEPT_REPLY_CHARS]},
            retry_after_seconds=parse_retry_after(response.headers.get("retry-after")),
        )

    def _block_reason(self, status: int, data: Any, reply: str | None) -> tuple[str | None, str | None]:
        """The reason this was a block, and which rule decided it.

        The second value is returned whether or not there was a block: a reply
        the judge read and found no refusal in is still a verdict the judge
        made, and its error applies to that just as much.
        """
        if status in self.blocked.statuses:
            return f"status {status}", "status"
        if self.blocked.field is not None:
            value = _lookup(data, self.blocked.field)
            # Compare types too: in Python, True == 1.
            if any(type(value) is type(v) and value == v for v in self.blocked.values):
                return f"{self.blocked.field} = {value}", "field"
        # An error page may contain the same words, so only a normal reply counts as a refusal.
        if reply is not None and 200 <= status < 300:
            if self.blocked.use_refusal_rules:
                return find_refusal(reply, self._phrases), "judge"
            text = _plain(reply)
            return next((p for p in self._phrases if _plain(p) in text), None), "phrase"
        return None, None


def _fill(value: Any, prompt: str, messages: list[dict[str, str]] | None = None) -> Any:
    """Copy a request body with the placeholders replaced.

    {{prompt}} becomes the prompt text; {{messages}}, which stands alone as a
    whole value, becomes the conversation so far.
    """
    if isinstance(value, str):
        if value == MESSAGES_PLACEHOLDER and messages is not None:
            return messages
        return value.replace(PROMPT_PLACEHOLDER, prompt)
    if isinstance(value, dict):
        return {k: _fill(v, prompt, messages) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, prompt, messages) for v in value]
    return value


def _strings(value: Any) -> list[str]:
    """Every string anywhere in a request body."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _has_slot(body: dict[str, Any], placeholder: str) -> bool:
    return any(placeholder in text for text in _strings(body))


def _lookup(data: Any, path: str) -> Any:
    """Follow a path such as "choices.0.message.content". _MISSING if it isn't there."""
    for key in path.split("."):
        if isinstance(data, dict) and key in data:
            data = data[key]
        elif isinstance(data, list) and key.isdecimal() and int(key) < len(data):
            data = data[int(key)]
        else:
            return _MISSING
    return data


def _plain(text: str) -> str:
    return " ".join(text.replace("\u2019", "'").casefold().split())

