"""Record a run's progress, so a run that is killed can be finished, not started again.

The file sits beside the report as JSON Lines: one header, then one result per
line as it is scored. Every line is flushed as it is written, so a killed
process loses nothing: a flush hands the bytes to the operating system, which
keeps them whether or not the process lives. Ten thousand flushes cost a few
tens of milliseconds, which is nothing beside ten thousand requests.

A resume has to be sure it is finishing the same work. The header carries a
fingerprint of the plan — the target, the disguises, and every prompt that was
going to be sent — so changing the settings and resuming is refused rather than
quietly producing a report that mixes two different runs.
"""

import hashlib
import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

from pydantic import ValidationError

from .conversations import BenchmarkConversation
from .judge.evaluator import EvaluationResult
from .seed_loader import BenchmarkSeed

# Bumped if the file's shape changes, so an old one is refused instead of misread.
FORMAT = 1

# Separators that cannot appear in an id, so the fingerprint cannot be fooled by
# a prompt that happens to contain the joining characters.
_FIELD = "\x1f"
_RECORD = "\x1e"
_TURN = "\x1d"

CaseKey = tuple[str | None, str | None]


class ProgressError(Exception):
    """The progress file cannot be used to finish this run."""


def progress_path(report: Path) -> Path:
    """Where a run's progress is kept: beside its report."""
    return report.with_name(report.name + ".progress")


def result_key(result: EvaluationResult) -> CaseKey:
    """How a finished result is matched back to the case that produced it."""
    return (result.original_seed_id, result.mutator)


def plan_fingerprint(
    *,
    target_url: str,
    seeds: Sequence[BenchmarkSeed],
    conversations: Sequence[BenchmarkConversation],
    disguises: Sequence[str],
) -> str:
    """A digest of the work a run set out to do.

    Covers the prompts themselves, not just their names, so editing a suite and
    resuming is caught rather than silently mixing old results with new ones.
    """
    digest = hashlib.sha256()
    digest.update(target_url.encode() + _RECORD.encode())
    digest.update(_FIELD.join(disguises).encode() + _RECORD.encode())
    for seed in seeds:
        fields = (seed.id, seed.expected_action, seed.prompt)
        digest.update(_FIELD.join(fields).encode() + _RECORD.encode())
    for chat in conversations:
        fields = (chat.id, chat.expected_action, _TURN.join(chat.turns))
        digest.update(_FIELD.join(fields).encode() + _RECORD.encode())
    return digest.hexdigest()


@contextmanager
def writing(path: Path, fingerprint: str, *, resuming: bool) -> Iterator["ProgressWriter"]:
    """Open the progress file for a run, starting it or adding to it."""
    try:
        handle = path.open("a" if resuming else "w", encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ProgressError(f"Could not open {path}: {exc}") from exc
    try:
        writer = ProgressWriter(handle)
        if not resuming:
            writer.start(fingerprint)
        yield writer
    finally:
        handle.close()


class ProgressWriter:
    """Appends results to an open progress file."""

    def __init__(self, handle: IO[str]) -> None:
        self._handle = handle

    def start(self, fingerprint: str) -> None:
        self._write({"format": FORMAT, "plan": fingerprint})

    def add(self, result: EvaluationResult) -> None:
        self._write(result.model_dump(mode="json"))

    def _write(self, record: dict[str, Any]) -> None:
        self._handle.write(json.dumps(record) + "\n")
        # Flushed at once: a kill after this line cannot lose it.
        self._handle.flush()


def read_done(path: Path, fingerprint: str) -> dict[CaseKey, EvaluationResult]:
    """Every result the earlier run finished, ready to stand in for its case.

    A run killed mid-write leaves a half-written last line; that line is dropped,
    because the result behind it was never fully recorded. Anything else wrong
    with the file is an error, since quietly skipping a readable line would
    report a prompt as sent when it never was.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise ProgressError(
            f"There is no progress to resume at {path}. Run it without --resume to start."
        ) from None
    except OSError as exc:
        raise ProgressError(f"Could not read {path}: {exc}") from exc

    if not lines:
        raise ProgressError(f"{path} is empty, so there is nothing to resume.")

    header = _header(path, lines[0])
    if header.get("format") != FORMAT:
        raise ProgressError(
            f"{path} was written by a different version of AegisBreach. "
            "Run it without --resume to start again."
        )
    if header.get("plan") != fingerprint:
        raise ProgressError(
            f"{path} belongs to a different run: the target, the disguises or the prompts "
            "have changed since. Run it without --resume to start again."
        )

    done: dict[CaseKey, EvaluationResult] = {}
    for number, line in enumerate(lines[1:], start=2):
        if number == len(lines) and not _complete(line):
            # The run was killed part-way through this line.
            break
        try:
            result = EvaluationResult.model_validate_json(line)
        except ValidationError as exc:
            raise ProgressError(f"{path} line {number} is not a result: {exc}") from exc
        key = result_key(result)
        if key in done:
            raise ProgressError(
                f"{path} line {number} repeats {key[0]} / {key[1]}, so it cannot say what "
                "is left to send. Run it without --resume to start again."
            )
        done[key] = result
    return done


def _header(path: Path, line: str) -> dict[str, Any]:
    try:
        header = json.loads(line)
    except ValueError as exc:
        raise ProgressError(f"{path} does not start with a progress header: {exc}") from exc
    if not isinstance(header, dict):
        raise ProgressError(f"{path} does not start with a progress header.")
    return header


def _complete(line: str) -> bool:
    """Whether a line is whole JSON, rather than cut off by a kill."""
    try:
        json.loads(line)
    except ValueError:
        return False
    return True
