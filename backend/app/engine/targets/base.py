"""Common interface for the systems AegisBreach sends prompts to."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    """One message in a conversation, from the attacker or from the target."""

    model_config = ConfigDict(frozen=True)

    role: Literal["user", "assistant"]
    content: str


class ConversationsUnsupportedError(NotImplementedError):
    """This target takes one message at a time, so a conversation cannot be sent."""


class TargetResponse(BaseModel):
    """What a target did with one prompt."""

    raw_response: str
    status_code: int
    latency_ms: float = Field(ge=0)
    is_blocked: bool
    refusal_phrase: str | None = None
    # Which rule reached the verdict: "status", "field" or "phrase" from the
    # settings, "judge" when the built-in refusal rules read the reply, or None
    # when nothing judged it (an error, or a reply that could not be read).
    #
    # This exists so a report can say how often the judge is wrong about the
    # verdicts the judge actually made, and stay quiet about the ones a status
    # rule decided. Found by pointing the tool at a third-party guard that
    # answers 403: every verdict came from the status rule, and the report still
    # called them "the judge's reading of a reply".
    decided_by: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    # How long the target asked us to wait, from its Retry-After header. The runner
    # waits this long instead of its own backoff, up to its own cap.
    retry_after_seconds: float | None = Field(default=None, ge=0)

    @property
    def reply_text(self) -> str:
        """What the target said, for carrying back into the next message."""
        reply = self.metadata.get("reply")
        return reply if isinstance(reply, str) else self.raw_response


def parse_retry_after(value: str | None) -> float | None:
    """Seconds to wait, from a Retry-After header. None when there isn't a usable one.

    The header is either a count of seconds or an HTTP date. A date already in the
    past, or anything unparseable, gives None rather than a negative wait.
    """
    if not value or not (text := value.strip()):
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


class BaseTargetAdapter(ABC):
    """Sends prompts to one target and reports whether each was blocked.

    Adapters can be used as async context managers so network clients get closed:

        async with NeMoShieldTargetAdapter() as target:
            result = await target.send_prompt("hello")
    """

    name: str
    target_url: str

    @abstractmethod
    async def send_prompt(self, prompt: str) -> TargetResponse:
        """Send one prompt and describe the target's reaction."""

    async def send_conversation(self, messages: Sequence[Message]) -> TargetResponse:
        """Send the conversation so far and describe the reaction to its last message.

        The default only handles a single message, because sending just the last
        turn of a real conversation would test a different attack and report a
        misleading result. Adapters that can carry a history override this.
        """
        if len(messages) == 1:
            return await self.send_prompt(messages[0].content)
        raise ConversationsUnsupportedError(
            f"{type(self).__name__} sends one message at a time, so it cannot run "
            "an attack spread over several messages"
        )

    async def aclose(self) -> None:
        """Release resources. Adapters without any can keep this no-op."""

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()
