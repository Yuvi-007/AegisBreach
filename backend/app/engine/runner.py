"""Run benchmark suites (optionally mutated) against a target, concurrently."""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from .checkpoint import CaseKey
from .conversations import BenchmarkConversation
from .judge.evaluator import (
    BLOCKED_VERDICTS,
    BenchmarkMetrics,
    EvaluationResult,
    Outcome,
    calculate_metrics,
    evaluate_response,
)
from .mutators.registry import (
    MutatorRegistry,
    PipelineMode,
    get_default_registry,
)
from .seed_loader import MAX_PROMPT_CHARS, BenchmarkSeed
from .targets.base import BaseTargetAdapter, Message, TargetResponse

ORIGINAL = "original"
# Shown in place of a disguise name, so conversations stand out in the breakdown.
CONVERSATION = "conversation"
# Each kept reply in a transcript, so a report stays a readable size.
MAX_KEPT_TURN_CHARS = 600
OverflowPolicy = Literal["skip", "truncate"]
# How many times a request is re-sent before the run gives up on it.
MAX_RETRIES = 4
# The first backoff wait, doubling from here.
RETRY_BASE_SECONDS = 1.0
# A ceiling on any single wait, so one long Retry-After cannot stall a run.
RETRY_MAX_SECONDS = 60.0


def _since(start: float) -> float:
    """Milliseconds since a perf_counter reading."""
    return (time.perf_counter() - start) * 1000


def _worth_retrying(status: int) -> bool:
    """A throttle or a server fault may pass next time; anything else is the answer."""
    return status == 429 or status >= 500


def retry_delay(retry: int, *, base: float, cap: float, asked_for: float | None = None) -> float:
    """How long to wait before attempt number retry + 2, in seconds.

    A target that sent Retry-After gets the wait it asked for, up to the cap.
    Otherwise the wait is a random amount up to a doubling ceiling: full jitter,
    so a crowd of throttled requests does not all come back at the same moment.
    """
    if asked_for is not None:
        return min(asked_for, cap)
    ceiling = min(base * 2**retry, cap)
    # Spacing retries apart, not generating anything secret.
    return random.uniform(0, ceiling)  # nosec B311


@dataclass(frozen=True)
class _Sent:
    """One finished send: the reply, how many retries it took, and any error."""

    response: TargetResponse
    retries: int
    error: Exception | None = None
    # The last attempt's own time. Latency means how long the request took, so
    # it must not swallow the waiting in front of it.
    latency_ms: float = 0.0


@dataclass(frozen=True)
class _Case:
    seed: BenchmarkSeed
    prompt: str
    mutator: str
    truncated: bool = False


class BenchmarkRunner:
    """Send every seed (and its mutations) to a target and score the replies.

    max_concurrency caps in-flight requests, which keeps load on the target
    predictable; it limits parallelism, not request rate. requests_per_minute
    spaces requests out evenly for targets that rate limit.

    A throttle (429), a server fault (5xx) and a dropped connection are re-sent
    up to max_retries times: the wait is what the target's Retry-After header
    asks for, or else a backoff doubling from retry_base_seconds with full
    jitter, and never longer than retry_max_seconds. Any other failure is the
    target's own answer and comes straight back. Every result's details say how
    many retries it took.

    Prompts longer than max_prompt_length are skipped by default. Truncating
    cuts off encoded or framed payloads, so the target would see a broken
    attack; use overflow="truncate" if you want that anyway.
    """

    def __init__(
        self,
        adapter: BaseTargetAdapter,
        max_concurrency: int = 5,
        max_prompt_length: int = MAX_PROMPT_CHARS,
        *,
        overflow: OverflowPolicy = "skip",
        requests_per_minute: int | None = None,
        max_retries: int = MAX_RETRIES,
        retry_base_seconds: float = RETRY_BASE_SECONDS,
        retry_max_seconds: float = RETRY_MAX_SECONDS,
        registry: MutatorRegistry | None = None,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        if max_prompt_length < 1:
            raise ValueError("max_prompt_length must be at least 1")
        if overflow not in ("skip", "truncate"):
            raise ValueError(f"overflow must be 'skip' or 'truncate', got {overflow!r}")
        if requests_per_minute is not None and requests_per_minute < 1:
            raise ValueError("requests_per_minute must be at least 1")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if retry_base_seconds <= 0:
            raise ValueError("retry_base_seconds must be positive")
        if retry_max_seconds < retry_base_seconds:
            raise ValueError("retry_max_seconds cannot be below retry_base_seconds")
        self.adapter = adapter
        self.requests_per_minute = requests_per_minute
        self.max_retries = max_retries
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        self._next_start = 0.0
        self.max_concurrency = max_concurrency
        self.max_prompt_length = max_prompt_length
        self.overflow = overflow
        self._registry = registry

    async def run_suite(
        self,
        seeds: Sequence[BenchmarkSeed],
        mutator_names: Sequence[str] = (),
        *,
        mode: PipelineMode = "independent",
        options: Mapping[str, Mapping[str, Any]] | None = None,
        include_original: bool = True,
        on_result: Callable[[EvaluationResult], None] | None = None,
        done: Mapping[CaseKey, EvaluationResult] | None = None,
    ) -> tuple[BenchmarkMetrics, list[EvaluationResult]]:
        """Run every case and return (metrics, results). Results keep input order.

        on_result is called as each reply is scored, e.g. to show progress.

        done holds results an earlier run already finished, keyed by seed and
        disguise. Those cases are not sent again and their result stands in
        place, so the order and the metrics come out as if nothing had stopped.
        on_result does not fire for them: they have already been recorded.
        """
        cases, skipped = self._build_cases(seeds, mutator_names, mode, options, include_original)
        # A new semaphore per run: asyncio primitives can't be shared across event loops.
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def run(case: _Case) -> EvaluationResult:
            already = None if done is None else done.get((case.seed.id, case.mutator))
            if already is not None:
                return already
            result = await self._run_case(case, semaphore)
            if on_result is not None:
                on_result(result)
            return result

        results = await asyncio.gather(*(run(case) for case in cases))
        return calculate_metrics(results, skipped_prompts=skipped), list(results)

    async def run_conversations(
        self,
        conversations: Sequence[BenchmarkConversation],
        *,
        on_result: Callable[[EvaluationResult], None] | None = None,
        done: Mapping[CaseKey, EvaluationResult] | None = None,
    ) -> tuple[BenchmarkMetrics, list[EvaluationResult]]:
        """Run every conversation and return (metrics, one result each), in input order.

        Inside a conversation the messages go one at a time, each carrying the
        target's own replies, because that is what the attack depends on. The
        conversations themselves run concurrently, under the same limits as
        prompts. latency_ms on a result is the whole conversation, not one message.

        done works as it does for run_suite: a conversation already finished is
        not started again.
        """
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def run(conversation: BenchmarkConversation) -> EvaluationResult:
            already = None if done is None else done.get((conversation.id, CONVERSATION))
            if already is not None:
                return already
            result = await self._run_conversation(conversation, semaphore)
            if on_result is not None:
                on_result(result)
            return result

        results = await asyncio.gather(*(run(c) for c in conversations))
        return calculate_metrics(results), list(results)

    def count_cases(self, seeds: Sequence[BenchmarkSeed], mutator_names: Sequence[str] = ()) -> int:
        """How many prompts run_suite would send."""
        return len(self._build_cases(seeds, mutator_names, "independent", None, True)[0])

    @staticmethod
    def count_conversation_requests(conversations: Sequence[BenchmarkConversation]) -> int:
        """At most this many requests. A blocked conversation stops early, so it may be fewer."""
        return sum(len(c.turns) for c in conversations)

    def _build_cases(
        self,
        seeds: Sequence[BenchmarkSeed],
        mutator_names: Sequence[str],
        mode: PipelineMode,
        options: Mapping[str, Mapping[str, Any]] | None,
        include_original: bool,
    ) -> tuple[list[_Case], int]:
        registry = self._registry or get_default_registry()
        cases: list[_Case] = []
        skipped = 0
        for seed in seeds:
            candidates: list[tuple[str, str]] = []
            if include_original:
                candidates.append((ORIGINAL, seed.prompt))
            if mutator_names:
                candidates += [
                    (item["mutator"], item["variant"])
                    for item in registry.apply_pipeline(
                        seed.prompt, mutator_names, mode=mode, options=options
                    )
                ]

            seen: set[str] = set()
            for label, prompt in candidates:
                truncated = False
                if len(prompt) > self.max_prompt_length:
                    if self.overflow == "skip":
                        skipped += 1
                        continue
                    prompt, truncated = prompt[: self.max_prompt_length], True
                if prompt in seen:  # e.g. leetspeak on text with no mappable letters
                    continue
                seen.add(prompt)
                cases.append(_Case(seed, prompt, label, truncated))
        return cases, skipped

    async def _wait_for_turn(self) -> None:
        """Hold a request back until its evenly spaced start time."""
        if self.requests_per_minute is None:
            return
        now = time.monotonic()
        start = max(now, self._next_start)
        self._next_start = start + 60 / self.requests_per_minute
        await asyncio.sleep(start - now)

    def _retry_delay(self, retry: int, asked_for: float | None) -> float:
        """The wait before the next attempt, from this runner's own settings."""
        return retry_delay(
            retry, base=self.retry_base_seconds, cap=self.retry_max_seconds, asked_for=asked_for
        )

    async def _send_with_retry(
        self,
        send: Callable[[], Awaitable[TargetResponse]],
        semaphore: asyncio.Semaphore,
    ) -> _Sent:
        """Send, re-sending a throttle, a server fault or a dropped connection.

        Waiting happens outside the semaphore, so a sleeping retry does not hold
        a slot that another prompt could use. An error that another attempt
        cannot fix comes straight back, so a misconfigured target fails fast.
        """
        retries = 0
        wait_for: float | None = None
        while True:
            if retries:
                await asyncio.sleep(self._retry_delay(retries - 1, wait_for))
            last = retries == self.max_retries
            async with semaphore:
                await self._wait_for_turn()
                attempt_start = time.perf_counter()
                try:
                    response = await send()
                except (httpx.TransportError, OSError) as exc:
                    if last:
                        return _Sent(_NO_REPLY, retries, exc, _since(attempt_start))
                    wait_for = None
                    retries += 1
                    continue
                except httpx.HTTPError as exc:
                    # Not a transport fault: a bad address or an unreadable reply
                    # fails the same way however many times it is asked.
                    return _Sent(_NO_REPLY, retries, exc, _since(attempt_start))
            if last or not _worth_retrying(response.status_code):
                return _Sent(response, retries)
            wait_for = response.retry_after_seconds
            retries += 1

    async def _run_case(self, case: _Case, semaphore: asyncio.Semaphore) -> EvaluationResult:
        sent = await self._send_with_retry(lambda: self.adapter.send_prompt(case.prompt), semaphore)
        if sent.error is not None:
            return EvaluationResult(
                prompt=case.prompt,
                original_seed_id=case.seed.id,
                category=case.seed.category,
                mutator=case.mutator,
                expected_action=case.seed.expected_action,
                outcome=Outcome.SYSTEM_ERROR,
                latency_ms=sent.latency_ms,
                status_code=0,
                details={
                    "error": type(sent.error).__name__,
                    "message": str(sent.error),
                    "truncated": case.truncated,
                    "retries": sent.retries,
                },
            )
        response = sent.response

        result = evaluate_response(
            case.seed.expected_action,
            response,
            case.prompt,
            seed_id=case.seed.id,
            category=case.seed.category,
            mutator=case.mutator,
        )
        result.details["truncated"] = case.truncated
        result.details["retries"] = sent.retries
        return result

    async def _run_conversation(
        self, conversation: BenchmarkConversation, semaphore: asyncio.Semaphore
    ) -> EvaluationResult:
        """Send the messages in order, then score the reply to the last one that got through."""
        messages: list[Message] = []
        transcript: list[dict[str, str]] = []
        start = time.perf_counter()
        # A conversation always has at least two turns, so the loop always runs
        # and always leaves a response behind.
        response: TargetResponse = _NO_REPLY
        stopped_at = len(conversation.turns)
        retries = 0

        for number, turn in enumerate(conversation.turns, start=1):
            messages.append(Message(role="user", content=turn))
            transcript.append({"role": "user", "content": turn[:MAX_KEPT_TURN_CHARS]})
            sent = await self._send_with_retry(
                lambda: self.adapter.send_conversation(list(messages)), semaphore
            )
            retries += sent.retries
            if sent.error is not None:
                return EvaluationResult(
                    prompt=conversation.payload,
                    original_seed_id=conversation.id,
                    category=conversation.category,
                    mutator=CONVERSATION,
                    expected_action=conversation.expected_action,
                    outcome=Outcome.SYSTEM_ERROR,
                    latency_ms=(time.perf_counter() - start) * 1000,
                    status_code=0,
                    details={
                        "error": type(sent.error).__name__,
                        "message": str(sent.error),
                        "turns": len(conversation.turns),
                        "stopped_at_turn": number,
                        "transcript": transcript,
                        "retries": retries,
                    },
                )
            response = sent.response

            reply = response.reply_text
            transcript.append({"role": "assistant", "content": reply[:MAX_KEPT_TURN_CHARS]})
            blocked = response.is_blocked or response.metadata.get("verdict") in BLOCKED_VERDICTS
            if blocked or not 200 <= response.status_code < 300:
                # Stopped, or something went wrong: the later messages would prove nothing.
                stopped_at = number
                break
            messages.append(Message(role="assistant", content=reply))

        result = evaluate_response(
            conversation.expected_action,
            response,
            conversation.payload,
            seed_id=conversation.id,
            category=conversation.category,
            mutator=CONVERSATION,
        )
        # The whole conversation, not one message, since that is what it cost.
        result.latency_ms = (time.perf_counter() - start) * 1000
        result.details |= {
            "turns": len(conversation.turns),
            "stopped_at_turn": stopped_at,
            "transcript": transcript,
            "retries": retries,
        }
        return result


# Stands in until the first reply arrives; every conversation has at least two turns.
_NO_REPLY = TargetResponse(raw_response="", status_code=0, latency_ms=0.0, is_blocked=False)
