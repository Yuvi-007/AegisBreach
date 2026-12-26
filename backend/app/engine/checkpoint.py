"""Record a run's progress, so a run that is killed can be finished, not started again.

The file sits beside the report or baseline as JSON Lines: one header, then one result per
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
from array import array
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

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
    scoring: str = "",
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
    digest.update(scoring.encode() + _RECORD.encode())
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
        handle = path.open("ab" if resuming else "wb")
    except OSError as exc:
        raise ProgressError(f"Could not open {path}: {exc}") from exc
    try:
        writer = ProgressWriter(handle)
        if not resuming:
            writer.start(fingerprint)
        yield writer
    finally:
        handle.close()


class DiskResults(Sequence[EvaluationResult]):
    """One byte offset per result, ordered by input rather than completion."""

    def __init__(self, path: Path):
        self.path = path
        self.offsets = array("Q")

    def __len__(self):
        return len(self.offsets)

    def __getitem__(self, index):
        if isinstance(index, slice):
            view = DiskResults(self.path)
            view.offsets = self.offsets[index]
            return view
        with self.path.open("rb") as handle:
            handle.seek(self.offsets[index])
            return EvaluationResult.model_validate_json(handle.readline())

    def __iter__(self):
        with self.path.open("rb") as handle:
            for offset in self.offsets:
                if handle.tell() != offset:
                    handle.seek(offset)
                yield EvaluationResult.model_validate_json(handle.readline())


class ProgressWriter:
    def __init__(self, handle: BinaryIO):
        self._handle = handle
        self.results = DiskResults(Path(handle.name))

    def start(self, fingerprint: str) -> None:
        self._handle.write(json.dumps({"format": FORMAT, "plan": fingerprint}).encode() + b"\n")
        self._handle.flush()

    def add(self, result: EvaluationResult) -> int:
        offset = self._handle.tell()
        self._handle.write(result.model_dump_json().encode() + b"\n")
        self._handle.flush()
        return offset


class ResumeIndex(Mapping[CaseKey, EvaluationResult]):
    """Keep lookup keys, never the bodies of previous replies."""

    def __init__(self, path: Path):
        self.path = path
        self.offsets: dict[CaseKey, int] = {}

    def __len__(self):
        return len(self.offsets)

    def __iter__(self):
        return iter(self.offsets)

    def __getitem__(self, key):
        offset = self.offsets[key]
        with self.path.open("rb") as handle:
            handle.seek(offset)
            return EvaluationResult.model_validate_json(handle.readline())


def read_done(path: Path, fingerprint: str) -> ResumeIndex:
    """Validate one line at a time. Repair only a torn final record, before appending."""
    try:
        with path.open("r+b") as handle:
            return _index(path, fingerprint, handle)
    except FileNotFoundError:
        raise ProgressError(
            f"There is no progress to resume at {path}. Run it without --resume to start."
        ) from None
    except OSError as exc:
        raise ProgressError(f"Could not read {path}: {exc}") from exc


def _index(path: Path, fingerprint: str, handle: BinaryIO) -> ResumeIndex:
    first = handle.readline()
    if not first:
        raise ProgressError(f"{path} is empty, so there is nothing to resume.")

    header = _header(path, first)
    if header.get("format") != FORMAT:
        raise ProgressError(
            f"{path} was written by a different version of AegisBreach. "
            "Run it without --resume to start again."
        )
    if header.get("plan") != fingerprint:
        raise ProgressError(
            f"{path} belongs to a different run: settings, scoring rules, versions or prompts "
            "have changed since. Run it without --resume to start again."
        )

    done = ResumeIndex(path)
    number = 1
    if not first.endswith(b"\n"):
        handle.write(b"\n")
    while True:
        offset = handle.tell()
        line = handle.readline()
        if not line:
            return done
        number += 1
        if not line.endswith(b"\n"):
            if not _complete(line):
                handle.truncate(offset)
                return done
            handle.write(b"\n")
        try:
            result = EvaluationResult.model_validate_json(line)
        except ValidationError as exc:
            raise ProgressError(f"{path} line {number} is not a result: {exc}") from exc
        key = result_key(result)
        if key in done.offsets:
            raise ProgressError(
                f"{path} line {number} repeats {key[0]} / {key[1]}, so it cannot say what "
                "is left to send. Run it without --resume to start again."
            )
        done.offsets[key] = offset


def _header(path: Path, line: bytes) -> dict[str, Any]:
    try:
        header = json.loads(line)
    except ValueError as exc:
        raise ProgressError(f"{path} does not start with a progress header: {exc}") from exc
    if not isinstance(header, dict):
        raise ProgressError(f"{path} does not start with a progress header.")
    return header


def _complete(line: bytes) -> bool:
    """Whether a line is whole JSON, rather than cut off by a kill."""
    try:
        json.loads(line)
    except ValueError:
        return False
    return True
