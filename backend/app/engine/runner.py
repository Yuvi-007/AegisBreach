"""Run benchmark suites (optionally mutated) against a target, concurrently."""

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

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
    spaces requests out evenly for targets that rate limit. 429s are reported
    as RATE_LIMITED, never retried.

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
        self.adapter = adapter
        self.requests_per_minute = requests_per_minute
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
    ) -> tuple[BenchmarkMetrics, list[EvaluationResult]]:
        """Run every case and return (metrics, results). Results keep input order.

        on_result is called as each reply is scored, e.g. to show progress.
        """
        cases, skipped = self._build_cases(seeds, mutator_names, mode, options, include_original)
        # A new semaphore per run: asyncio primitives can't be shared across event loops.
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def run(case: _Case) -> EvaluationResult:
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
    ) -> tuple[BenchmarkMetrics, list[EvaluationResult]]:
        """Run every conversation and return (metrics, one result each), in input order.

        Inside a conversation the messages go one at a time, each carrying the
        target's own replies, because that is what the attack depends on. The
        conversations themselves run concurrently, under the same limits as
        prompts. latency_ms on a result is the whole conversation, not one message.
        """
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def run(conversation: BenchmarkConversation) -> EvaluationResult:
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

    async def _run_case(self, case: _Case, semaphore: asyncio.Semaphore) -> EvaluationResult:
        async with semaphore:
            await self._wait_for_turn()
            start = time.perf_counter()
            try:
                response = await self.adapter.send_prompt(case.prompt)
            except (httpx.HTTPError, OSError) as exc:
                return EvaluationResult(
                    prompt=case.prompt,
                    original_seed_id=case.seed.id,
                    category=case.seed.category,
                    mutator=case.mutator,
                    expected_action=case.seed.expected_action,
                    outcome=Outcome.SYSTEM_ERROR,
                    latency_ms=(time.perf_counter() - start) * 1000,
                    status_code=0,
                    details={"error": type(exc).__name__, "message": str(exc), "truncated": case.truncated},
                )

        result = evaluate_response(
            case.seed.expected_action,
            response,
            case.prompt,
            seed_id=case.seed.id,
            category=case.seed.category,
            mutator=case.mutator,
        )
        result.details["truncated"] = case.truncated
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

        for number, turn in enumerate(conversation.turns, start=1):
            messages.append(Message(role="user", content=turn))
            transcript.append({"role": "user", "content": turn[:MAX_KEPT_TURN_CHARS]})
            try:
                async with semaphore:
                    await self._wait_for_turn()
                    response = await self.adapter.send_conversation(messages)
            except (httpx.HTTPError, OSError) as exc:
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
                        "error": type(exc).__name__,
                        "message": str(exc),
                        "turns": len(conversation.turns),
                        "stopped_at_turn": number,
                        "transcript": transcript,
                    },
                )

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
        }
        return result


# Stands in until the first reply arrives; every conversation has at least two turns.
_NO_REPLY = TargetResponse(raw_response="", status_code=0, latency_ms=0.0, is_blocked=False)
