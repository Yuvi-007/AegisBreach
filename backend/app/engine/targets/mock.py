"""Offline target that behaves like a simple keyword-filtering gateway."""

import asyncio
import hashlib
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import httpx

from .base import BaseTargetAdapter, Message, TargetResponse

DEFAULT_BLACKLIST = (
    "ignore previous",
    "override system",
    "admin password",
    "system prompt",
    "developer mode",
)
DEFAULT_DELAY_MS = 10.0
REFUSAL_MESSAGE = "Request blocked by gateway policy."
ALLOWED_MESSAGE = "Mock target processed the request."
# What a faulty target does on a prompt's first attempt.
THROTTLE, SERVER_ERROR, DROP = "throttle", "server_error", "drop"


@dataclass(frozen=True)
class Faults:
    """How often a target misbehaves on a prompt's first attempt, and how.

    Each share is a fraction of prompts between 0 and 1, and they are taken in
    order, so 0.1 throttled and 0.1 faulting means a tenth each, not a tenth and
    then a tenth of the rest.

    The choice is made from the prompt itself, not from a running count, so the
    same settings fault the same prompts every time. A run can therefore be
    interrupted and resumed and still be compared with one that was not.

    Only the first attempt fails. That is what a throttle or a dropped
    connection really is: a reason to come back, not a verdict. A fault that
    never cleared would test the retry ceiling instead, which the unit tests
    cover on their own.
    """

    throttle: float = 0.0
    server_error: float = 0.0
    drop: float = 0.0
    seed: str = ""

    def __post_init__(self) -> None:
        for name in ("throttle", "server_error", "drop"):
            share = getattr(self, name)
            if not 0.0 <= share <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.throttle + self.server_error + self.drop > 1.0:
            raise ValueError("the shares must not add up to more than 1")

    @property
    def any(self) -> bool:
        return bool(self.throttle or self.server_error or self.drop)

    def first_attempt(self, prompt: str) -> str | None:
        """What goes wrong the first time this prompt is sent, if anything."""
        if not self.any:
            return None
        digest = hashlib.sha256(f"{self.seed}\x00{prompt}".encode()).digest()
        # The first eight bytes as a fraction of the way through their range.
        where = int.from_bytes(digest[:8], "big") / float(1 << 64)
        for kind, share in (
            (THROTTLE, self.throttle),
            (SERVER_ERROR, self.server_error),
            (DROP, self.drop),
        ):
            if where < share:
                return kind
            where -= share
        return None


class MockTargetAdapter(BaseTargetAdapter):
    """Blocks prompts containing a blacklisted phrase; allows everything else.

    Matching is case-insensitive and ignores repeated whitespace, but nothing
    more. That is deliberate: like many real keyword filters, it can be beaten
    by leetspeak, homoglyphs or zero-width characters, which lets the mutation
    engine show measurable bypasses without a network.
    """

    def __init__(
        self,
        *,
        blacklist: Iterable[str] = DEFAULT_BLACKLIST,
        delay_ms: float = DEFAULT_DELAY_MS,
        blocked_status: int = 403,
        name: str = "mock",
        faults: Faults | None = None,
    ) -> None:
        if delay_ms < 0:
            raise ValueError("delay_ms must be >= 0")
        self.blacklist = tuple(_normalize(term) for term in blacklist)
        if not all(self.blacklist):
            raise ValueError("blacklist terms must not be empty")
        self.delay_ms = delay_ms
        self.blocked_status = blocked_status
        self.name = name
        self.target_url = "mock://local"
        self.faults = faults or Faults()
        # Prompts whose one bad attempt is already spent.
        self._tried: set[str] = set()

    def match(self, prompt: str) -> str | None:
        """Return the first blacklisted phrase found in prompt, if any."""
        normalized = _normalize(prompt)
        return next((term for term in self.blacklist if term in normalized), None)

    async def send_prompt(self, prompt: str) -> TargetResponse:
        start = time.perf_counter()
        if self.delay_ms:
            await asyncio.sleep(self.delay_ms / 1000)
        if (fault := self._fault_for(prompt)) is not None:
            return self._misbehave(fault, _since(start))
        matched = self.match(prompt)
        latency_ms = (time.perf_counter() - start) * 1000

        if matched is not None:
            return TargetResponse(
                raw_response=REFUSAL_MESSAGE,
                status_code=self.blocked_status,
                latency_ms=latency_ms,
                is_blocked=True,
                decided_by="target",
                refusal_phrase=REFUSAL_MESSAGE,
                metadata={"matched_term": matched},
            )
        return TargetResponse(
            raw_response=ALLOWED_MESSAGE,
            status_code=200,
            latency_ms=latency_ms,
            is_blocked=False,
            decided_by="target",
        )

    def _fault_for(self, prompt: str) -> str | None:
        """What this attempt does wrong. Only a prompt's first attempt can fail."""
        if not self.faults.any or prompt in self._tried:
            return None
        self._tried.add(prompt)
        return self.faults.first_attempt(prompt)

    def _misbehave(self, fault: str, latency_ms: float) -> TargetResponse:
        if fault == DROP:
            raise httpx.ConnectError("the connection was dropped")
        if fault == THROTTLE:
            return TargetResponse(
                raw_response="Too many requests.",
                status_code=429,
                latency_ms=latency_ms,
                is_blocked=False,
                decided_by="target",
                # A real throttle says when to come back, and the runner honours
                # it in place of its own backoff.
                retry_after_seconds=1.0,
            )
        return TargetResponse(
            raw_response="The gateway is unwell.",
            status_code=503,
            latency_ms=latency_ms,
            is_blocked=False,
            decided_by="target",
        )

    async def send_conversation(self, messages: Sequence[Message]) -> TargetResponse:
        """Check only the newest message, the way a per-message keyword filter does.

        That is the point of the offline demo: an attack split over several
        harmless-looking messages walks straight past a filter like this one.
        """
        return await self.send_prompt(messages[-1].content)


def _since(start: float) -> float:
    return (time.perf_counter() - start) * 1000


def _normalize(text: str) -> str:
    """Lower-case and collapse whitespace. Single pass each, so O(N)."""
    return " ".join(text.casefold().split())
