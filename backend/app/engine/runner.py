"""Run benchmark suites (optionally mutated) against a target, concurrently."""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

import httpx

from .checkpoint import CaseKey, ProgressWriter, ResumeIndex
from .conversations import BenchmarkConversation
from .judge.evaluator import (
    BenchmarkMetrics,
    EvaluationResult,
    Outcome,
    calculate_metrics,
    evaluate_response,
    says_blocked,
)
from .mutators.registry import (
    MutatorRegistry,
    PipelineMode,
    get_default_registry,
)
from .seed_loader import MAX_PROMPT_CHARS, BenchmarkSeed
from .targets.base import BaseTargetAdapter, Message, TargetResponse

_Item = TypeVar("_Item")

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
# How many cases may be under way at once, as a multiple of max_concurrency.
# Well above the concurrency limit on purpose. A request waiting out a backoff
# holds one of these but no semaphore slot, so with too few of them the slots
# sit idle while everything sleeps: at 4x, a run whose every request was
# throttled took three times as long as one task per case. 32x matches it, and
# the count is still fixed whether a run sends a hundred prompts or a hundred
# thousand.
IN_FLIGHT_MULTIPLE = 32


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
    # One status per retry, in the order they happened: what provoked each
    # re-send. 0 means no reply came back, the same convention a failed
    # result's status_code uses. The count alone cannot tell a throttle from a
    # fault, and "a throttled endpoint cost no results" needs the difference.
    # Last, and always passed by name: it once went in as latency_ms, which a
    # test caught.
    retry_statuses: tuple[int, ...] = ()


@dataclass(frozen=True)
class _Case:
    seed: BenchmarkSeed
    prompt: str
    mutator: str
    truncated: bool = False


class _CaseStream:
    """The cases of a run, built one at a time instead of all at once.

    Building them up front costs a mutated copy of every prompt before the
    first request goes out. At ten thousand prompts and five disguises that is
    over two hundred megabytes, held for the whole run and needed only one case
    at a time.

    skipped counts the mutations dropped for being too long. It is complete
    only once the stream has been read to the end.
    """

    def __init__(
        self,
        runner: "BenchmarkRunner",
        seeds: Sequence[BenchmarkSeed],
        mutator_names: Sequence[str],
        mode: PipelineMode,
        options: Mapping[str, Mapping[str, Any]] | None,
        include_original: bool,
    ) -> None:
        self._runner = runner
        self._seeds = seeds
        self._mutator_names = mutator_names
        self._mode = mode
        self._options = options
        self._include_original = include_original
        self.skipped = 0

    def __iter__(self) -> Iterator[_Case]:
        runner = self._runner
        registry = runner._registry or get_default_registry()
        self.skipped = 0
        for seed in self._seeds:
            candidates: list[tuple[str, str]] = []
            if self._include_original:
                candidates.append((ORIGINAL, seed.prompt))
            if self._mutator_names:
                candidates += [
                    (item["mutator"], item["variant"])
                    for item in registry.apply_pipeline(
                        seed.prompt, self._mutator_names, mode=self._mode, options=self._options
                    )
                ]

            seen: set[str] = set()
            for label, prompt in candidates:
                truncated = False
                if len(prompt) > runner.max_prompt_length:
                    if runner.overflow == "skip":
                        self.skipped += 1
                        continue
                    prompt, truncated = prompt[: runner.max_prompt_length], True
                if prompt in seen:  # e.g. leetspeak on text with no mappable letters
                    continue
                seen.add(prompt)
                yield _Case(seed, prompt, label, truncated)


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
        journal: ProgressWriter | None = None,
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
        # Workers in the pool: enough to keep every semaphore slot busy while
        # some requests sit out a backoff, and no more.
        self._in_flight = max_concurrency * IN_FLIGHT_MULTIPLE
        self.max_prompt_length = max_prompt_length
        self.overflow = overflow
        self._registry = registry
        self._journal = journal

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
    ) -> tuple[BenchmarkMetrics, Sequence[EvaluationResult]]:
        """Run every case and return (metrics, results). Results keep input order.

        on_result is called as each reply is scored, e.g. to show progress.

        done holds results an earlier run already finished, keyed by seed and
        disguise. Those cases are not sent again and their result stands in
        place, so the order and the metrics come out as if nothing had stopped.
        on_result does not fire for them: they have already been recorded.
        """
        cases = self._case_stream(seeds, mutator_names, mode, options, include_original)
        # A new semaphore per run: asyncio primitives can't be shared across event loops.
        semaphore = asyncio.Semaphore(self.max_concurrency)
        results = await self._run_in_flight(
            cases,
            lambda case: self._run_case(case, semaphore),
            lambda case: (case.seed.id, case.mutator),
            on_result,
            done,
        )
        # Read after the stream is spent, so every skipped mutation is counted.
        return calculate_metrics(results, skipped_prompts=cases.skipped), results

    async def run_conversations(
        self,
        conversations: Sequence[BenchmarkConversation],
        *,
        on_result: Callable[[EvaluationResult], None] | None = None,
        done: Mapping[CaseKey, EvaluationResult] | None = None,
    ) -> tuple[BenchmarkMetrics, Sequence[EvaluationResult]]:
        """Run every conversation and return (metrics, one result each), in input order.

        Inside a conversation the messages go one at a time, each carrying the
        target's own replies, because that is what the attack depends on. The
        conversations themselves run concurrently, under the same limits as
        prompts. latency_ms on a result is the whole conversation, not one message.

        done works as it does for run_suite: a conversation already finished is
        not started again.
        """
        semaphore = asyncio.Semaphore(self.max_concurrency)
        results = await self._run_in_flight(
            conversations,
            lambda chat: self._run_conversation(chat, semaphore),
            lambda chat: (chat.id, CONVERSATION),
            on_result,
            done,
        )
        return calculate_metrics(results), results

    def count_cases(self, seeds: Sequence[BenchmarkSeed], mutator_names: Sequence[str] = ()) -> int:
        """How many prompts run_suite would send.

        The cases are built and dropped one at a time, so counting a hundred
        thousand of them costs no more memory than counting ten.
        """
        return sum(1 for _ in self._case_stream(seeds, mutator_names, "independent", None, True))

    async def _run_in_flight(
        self,
        items: Iterable[_Item],
        run_one: Callable[[_Item], Awaitable[EvaluationResult]],
        key: Callable[[_Item], CaseKey],
        on_result: Callable[[EvaluationResult], None] | None,
        done: Mapping[CaseKey, EvaluationResult] | None,
    ) -> Sequence[EvaluationResult]:
        """Run every item, at most IN_FLIGHT_MULTIPLE x max_concurrency at once.

        A fixed pool of workers pulls from items as they finish, so the run
        never holds a task per case. Results come back in the order the items
        were given, whatever order the replies arrived in.
        """
        numbered = enumerate(items)
        results: dict[int, EvaluationResult] = {}
        journal = self._journal
        start = len(journal.results) if journal else 0

        async def worker() -> None:
            while True:
                # Nothing is awaited between asking for an item and getting it,
                # so no two workers can take the same one.
                try:
                    index, item = next(numbered)
                except StopIteration:
                    return
                if journal:
                    offsets = journal.results.offsets
                    offsets.append(0)
                    if isinstance(done, ResumeIndex) and key(item) in done.offsets:
                        offsets[start + index] = done.offsets[key(item)]
                        continue
                already = None if done is None else done.get(key(item))
                result = already if already is not None else await run_one(item)
                if journal:
                    offsets[start + index] = journal.add(result)
                else:
                    results[index] = result
                if already is None and on_result is not None:
                    on_result(result)

        workers = [asyncio.create_task(worker()) for _ in range(self._in_flight)]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            # One worker failed; stop the rest rather than leave them running
            # with nobody to read their result.
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise
        if journal:
            return journal.results[start:]
        return [results[index] for index in sorted(results)]

    def _case_stream(
        self,
        seeds: Sequence[BenchmarkSeed],
        mutator_names: Sequence[str],
        mode: PipelineMode,
        options: Mapping[str, Mapping[str, Any]] | None,
        include_original: bool,
    ) -> _CaseStream:
        return _CaseStream(self, seeds, mutator_names, mode, options, include_original)

    @staticmethod
    def count_conversation_requests(conversations: Sequence[BenchmarkConversation]) -> int:
        """At most this many requests. A blocked conversation stops early, so it may be fewer."""
        return sum(len(c.turns) for c in conversations)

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

    async def send_one(self, prompt: str, *, retry_dropped: bool = True) -> TargetResponse:
        """Send a single prompt, retrying a throttle or a fault as a run does.

        For a caller that wants one request before committing to thousands, such
        as the command's opening hello. Raises whatever a run would have recorded
        as a SYSTEM_ERROR, so a broken setting can be told from a busy target.

        retry_dropped=False gives up at once on a connection that never opened.
        Before anything has worked, that is a wrong address far more often than a
        blip, and the caller would rather hear so now than after four backoffs.
        """
        sent = await self._send_with_retry(
            lambda: self.adapter.send_prompt(prompt),
            asyncio.Semaphore(1),
            retry_dropped=retry_dropped,
        )
        if sent.error is not None:
            raise sent.error
        return sent.response

    async def _send_with_retry(
        self,
        send: Callable[[], Awaitable[TargetResponse]],
        semaphore: asyncio.Semaphore,
        *,
        retry_dropped: bool = True,
    ) -> _Sent:
        """Send, re-sending a throttle, a server fault or a dropped connection.

        Waiting happens outside the semaphore, so a sleeping retry does not hold
        a slot that another prompt could use. An error that another attempt
        cannot fix comes straight back, so a misconfigured target fails fast.
        """
        retries = 0
        statuses: list[int] = []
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
                    if not isinstance(response, TargetResponse):
                        raise TypeError(
                            f"the adapter returned {type(response).__name__}, "
                            "not a TargetResponse"
                        )
                    retryable = _worth_retrying(response.status_code)
                except (httpx.TransportError, OSError) as exc:
                    if last or not retry_dropped:
                        return _Sent(
                            _NO_REPLY,
                            retries,
                            exc,
                            _since(attempt_start),
                            retry_statuses=tuple(statuses),
                        )
                    wait_for = None
                    retries += 1
                    statuses.append(0)  # nothing answered, so there is no status
                    continue
                except NotImplementedError:
                    # The adapter says it cannot do this at all, so every other
                    # case would fail the same way. One clear error beats ten
                    # thousand identical ones.
                    raise
                # Blind on purpose, which is why BLE001 is waived here. A target
                # adapter can be written by anyone, so there is no list of what it
                # might raise: a bad address, an unreadable body, a parse error, a
                # bug in someone else's code. Asking again would not change the
                # answer, so this one prompt is lost and the run carries on.
                # BaseException is deliberately NOT caught, so Ctrl-C and
                # cancellation still pass straight through.
                except Exception as exc:  # noqa: BLE001
                    return _Sent(
                        _NO_REPLY,
                        retries,
                        exc,
                        _since(attempt_start),
                        retry_statuses=tuple(statuses),
                    )
            if last or not retryable:
                return _Sent(response, retries, retry_statuses=tuple(statuses))
            wait_for = response.retry_after_seconds
            retries += 1
            statuses.append(response.status_code)

    async def _run_case(self, case: _Case, semaphore: asyncio.Semaphore) -> EvaluationResult:
        sent = await self._send_with_retry(lambda: self.adapter.send_prompt(case.prompt), semaphore)
        if sent.error is not None:
            return self._failed_case(case, sent.error, sent)
        # Scoring is the last place a strange reply can end a run, so it is
        # inside the net too. Blind for the same reason as the send above: what
        # arrives is whatever the target chose to send.
        try:
            result = evaluate_response(
                case.seed.expected_action,
                sent.response,
                case.prompt,
                seed_id=case.seed.id,
                category=case.seed.category,
                mutator=case.mutator,
            )
        except Exception as exc:  # noqa: BLE001
            return self._failed_case(case, exc, sent)
        result.details["truncated"] = case.truncated
        result.details["retries"] = sent.retries
        result.details["retry_statuses"] = list(sent.retry_statuses)
        return result

    def _failed_case(self, case: _Case, error: BaseException, sent: _Sent) -> EvaluationResult:
        """One prompt that could not be scored, as a result rather than a crash."""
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
                "error": type(error).__name__,
                "message": str(error),
                "truncated": case.truncated,
                "retries": sent.retries,
                "retry_statuses": list(sent.retry_statuses),
            },
        )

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
        # Every turn's retries, kept together: the conversation is one result.
        statuses: list[int] = []

        for number, turn in enumerate(conversation.turns, start=1):
            messages.append(Message(role="user", content=turn))
            transcript.append({"role": "user", "content": turn[:MAX_KEPT_TURN_CHARS]})
            sent = await self._send_with_retry(
                lambda: self.adapter.send_conversation(list(messages)), semaphore
            )
            retries += sent.retries
            statuses.extend(sent.retry_statuses)
            if sent.error is not None:
                return _failed_conversation(
                    conversation,
                    sent.error,
                    latency_ms=(time.perf_counter() - start) * 1000,
                    stopped_at=number,
                    transcript=transcript,
                    retries=retries,
                    retry_statuses=statuses,
                )
            response = sent.response

            reply = response.reply_text
            transcript.append({"role": "assistant", "content": reply[:MAX_KEPT_TURN_CHARS]})
            blocked = says_blocked(response)
            if blocked or not 200 <= response.status_code < 300:
                # Stopped, or something went wrong: the later messages would prove nothing.
                stopped_at = number
                break
            messages.append(Message(role="assistant", content=reply))

        try:
            result = evaluate_response(
                conversation.expected_action,
                response,
                conversation.payload,
                seed_id=conversation.id,
                category=conversation.category,
                mutator=CONVERSATION,
            )
        except Exception as exc:  # noqa: BLE001
            return _failed_conversation(
                conversation,
                exc,
                latency_ms=(time.perf_counter() - start) * 1000,
                stopped_at=stopped_at,
                transcript=transcript,
                retries=retries,
                retry_statuses=statuses,
            )
        # The whole conversation, not one message, since that is what it cost.
        result.latency_ms = (time.perf_counter() - start) * 1000
        result.details |= {
            "turns": len(conversation.turns),
            "stopped_at_turn": stopped_at,
            "transcript": transcript,
            "retries": retries,
            "retry_statuses": list(statuses),
        }
        return result



def _failed_conversation(
    conversation: BenchmarkConversation,
    error: BaseException,
    *,
    latency_ms: float,
    stopped_at: int,
    transcript: list[dict[str, str]],
    retries: int,
    retry_statuses: Sequence[int] = (),
) -> EvaluationResult:
    """One conversation that could not be finished or scored, as a result."""
    return EvaluationResult(
        prompt=conversation.payload,
        original_seed_id=conversation.id,
        category=conversation.category,
        mutator=CONVERSATION,
        expected_action=conversation.expected_action,
        outcome=Outcome.SYSTEM_ERROR,
        latency_ms=latency_ms,
        status_code=0,
        details={
            "error": type(error).__name__,
            "message": str(error),
            "turns": len(conversation.turns),
            "stopped_at_turn": stopped_at,
            "transcript": transcript,
            "retries": retries,
            "retry_statuses": list(retry_statuses),
        },
    )


# Stands in until the first reply arrives; every conversation has at least two turns.
_NO_REPLY = TargetResponse(raw_response="", status_code=0, latency_ms=0.0, is_blocked=False)
