"""Common interface for the systems AegisBreach sends prompts to."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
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
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def reply_text(self) -> str:
        """What the target said, for carrying back into the next message."""
        reply = self.metadata.get("reply")
        return reply if isinstance(reply, str) else self.raw_response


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
