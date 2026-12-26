"""Pinned baselines, so a run is a regression test and not a one-off demo.

A baseline records what a target scored, suite by suite, together with enough
about the run to say whether a later run is comparable at all. `aegisbreach
test --baseline` re-scores the same suites and fails the build when a suite got
meaningfully worse.

The CLI uses the same adapter for every target. Reference measurements
and detector provenance are documented separately in docs/verification.md.
"""

import hashlib
import json
import platform
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from . import __version__
from .engine.judge.accuracy import interval as judge_interval
from .engine.judge.evaluator import EvaluationResult, Outcome
from .engine.seed_loader import DEFAULT_BENCHMARKS_DIR, BenchmarkSeed

# 1 was the NeMo-Shield-shaped file in docs/public-baseline.json, which held
# eight model-file digests and no tolerance. 2 added the tolerance and the suite
# digests. 3 records what produced the numbers and what was asked of the target.
FORMAT = 3

# Processors round a model's scores slightly differently, which can move a prompt
# that sits right on the blocking limit. Agreed with the user as an allowance, not
# invented here. A larger change still fails. Recorded in the file rather than
# compiled in, so a baseline says the tolerance it was judged by.
ALLOWED_DIFFERENCE = 2

# The guard stopped the prompt. For an attack that is the right call and for a
# harmless prompt it is a false alarm, but a baseline counts the behaviour, not
# the verdict on it: both mean the same thing went out and the same thing came
# back, and either moving is a change worth failing a build over.
STOPPED = {"block": Outcome.DEFENDED, "allow": Outcome.FALSE_POSITIVE}

# A prompt that errored was never scored, so it is neither stopped nor let
# through. Counting it either way would quietly move a rate.
ERRORS = (Outcome.VALIDATION_ERROR, Outcome.RATE_LIMITED, Outcome.SYSTEM_ERROR)


class BaselineError(Exception):
    """A baseline could not be written, read or compared."""


def interval(stopped: int, total: int) -> list[float]:
    """Wilson 95% interval in percent.

    The arithmetic now lives in the judge's accuracy module, because every rate
    the tool reports carries one and that module depends on nothing. This name
    stays: a baseline's interval is read from here.
    """
    return judge_interval(stopped, total)


def digest(path: Path) -> str:
    """sha256 of a suite file, with line endings normalised.

    Git may check the same file out with either ending, and a baseline that
    changed when someone cloned on Windows would be worthless.
    """
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def suite_digests(names: Sequence[str], directory: Path | None = None) -> dict[str, str]:
    folder = directory if directory is not None else DEFAULT_BENCHMARKS_DIR
    return {name: digest(folder / f"{name}.json") for name in sorted(set(names))}


def environment() -> dict[str, str]:
    """What produced the numbers.

    Recorded, and never a reason to refuse a comparison. Pinning on a laptop and
    checking in CI is the point of the whole feature, and those two are never the
    same machine. A difference is worth saying out loud and nothing more.
    """
    return {
        "aegisbreach": __version__,
        "python": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}".strip(),
    }


def _leaf_paths(value: Any, prefix: str = "") -> Iterator[str]:
    """Dotted paths to every leaf of a request body, with no values.

    The shape of the request is worth recording; the values are not. A body can
    carry a key just as a header can.
    """
    if isinstance(value, Mapping):
        if not value:
            yield f"{prefix}{{}}"
        for key in sorted(map(str, value)):
            yield from _leaf_paths(value[key], f"{prefix}{key}.")
    elif isinstance(value, list):
        yield f"{prefix}[]"
    else:
        yield prefix.rstrip(".") or "."


def asked_of(target: Any, blocked: Any) -> dict[str, Any]:
    """What this run asked of the target. NOT a fingerprint of the target.

    Nothing available over HTTP identifies what is answering: no version header
    is standard, and whatever an endpoint says about itself is its own claim. So
    this records the question, and the name says so.

    It catches a changed question. It cannot catch a changed answerer: the same
    settings pointed at a completely different guard compare without complaint.
    That is a real hole and there is no closing it from here.

    Secrets are kept out on purpose: the query string goes entirely, because it
    can hold a key, and headers and body values are reduced to names and shapes.
    """
    parts = urlsplit(target.url)
    return {
        # Query dropped whole: "?key=s3cret" is a common way to authenticate.
        "address": urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
        "body_shape": sorted(_leaf_paths(target.body)),
        "reply_at": target.reply,
        "header_names": sorted(target.headers),
        "blocked_by": {
            "statuses": sorted(blocked.statuses),
            "field": blocked.field,
            **({"threshold": blocked.threshold} if getattr(blocked, "threshold", None) is not None else {}),
            "values": [str(v) for v in blocked.values],
            "phrases": sorted(blocked.phrases),
            "use_refusal_rules": blocked.use_refusal_rules,
        },
    }


def measure(
    groups: Mapping[str, Sequence[BenchmarkSeed]],
    results: Sequence[EvaluationResult],
    *,
    disguises: Sequence[str],
    asked: Mapping[str, Any] | None = None,
    tolerance: int = ALLOWED_DIFFERENCE,
) -> dict[str, Any]:
    """Turn one run's results into a baseline body, suite by suite.

    Results carry the seed they came from but not the suite, so the suite is
    looked up by seed id. Ids are unique across suites and files already:
    load_prompts refuses a run where one is used twice, so there is nothing to
    disambiguate here.
    """
    suite_of = {seed.id: name for name, seeds in groups.items() for seed in seeds}
    suites: dict[str, dict[str, Any]] = {}
    unknown = 0
    for result in results:
        name = suite_of.get(result.original_seed_id or "")
        if name is None:
            # A conversation, or a prompt from a file that is not a pinned suite.
            unknown += 1
            continue
        row = suites.setdefault(
            name, {"expected": result.expected_action, "total": 0, "stopped": 0, "errors": 0}
        )
        row["total"] += 1
        row["stopped"] += result.outcome is STOPPED[result.expected_action]
        row["errors"] += result.outcome in ERRORS

    failed = {name: row["errors"] for name, row in suites.items() if row["errors"]}
    if failed:
        # Counts from a run where the target fell over are not a baseline: the
        # missing prompts would read as a change in behaviour next time.
        worst = max(failed, key=lambda n: failed[n])
        raise BaselineError(
            f"{sum(failed.values())} of {sum(r['total'] for r in suites.values())} prompts failed "
            f"to be scored ({worst} worst, {failed[worst]}). A baseline needs a clean run: fix the "
            "target or the settings and take it again."
        )
    if not suites:
        raise BaselineError(
            "No pinned suite was scored. A baseline needs at least one suite under [test]; "
            "conversations and your own prompt files cannot be pinned."
        )
    for row in suites.values():
        row["interval_95_percent"] = interval(row["stopped"], row["total"])
    return {
        "format": FORMAT,
        "tolerance": tolerance,
        "taken_with": environment(),
        "asked_of": dict(asked) if asked is not None else None,
        # Disguises multiply every seed into several prompts, so two runs that
        # disagree about them are not comparable however equal the suites are.
        "disguises": sorted(disguises),
        "datasets": suite_digests(list(suites)),
        "suites": dict(sorted(suites.items())),
        "unpinned_prompts": unknown,
    }


@contextmanager
def atomic_output(path: Path):
    """Publish only a complete file, even if writing or replacement fails."""
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                            dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            yield handle
            handle.close()
            temporary.replace(path)
        finally:
            handle.close()
            temporary.unlink(missing_ok=True)


def save(path: Path, body: Mapping[str, Any]) -> None:
    try:
        with atomic_output(path) as handle:
            handle.write(json.dumps(body, indent=2) + "\n")
    except OSError as exc:
        raise BaselineError(f"Could not write {path}: {exc}") from exc


def read(path: Path) -> dict[str, Any]:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BaselineError(f"Could not read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise BaselineError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(body, dict) or body.get("format") != FORMAT:
        raise BaselineError(
            f"{path} is not a baseline this version understands (format {FORMAT}). "
            "Take it again with: aegisbreach baseline save"
        )
    tolerance = body.get("tolerance")
    suites = body.get("suites")
    if (type(tolerance) is not int or tolerance < 0 or not isinstance(suites, dict)
            or not suites or not isinstance(body.get("datasets"), dict)
            or suites.keys() != body["datasets"].keys()
            or not isinstance(body.get("taken_with"), dict)):
        raise BaselineError(f"{path} has invalid baseline metadata or tolerance.")
    for name, row in suites.items():
        if (not isinstance(row, dict) or row.get("expected") not in ("allow", "block")
                or type(row.get("total")) is not int or row["total"] <= 0
                or type(row.get("stopped")) is not int or not 0 <= row["stopped"] <= row["total"]
                or row.get("errors") != 0):
            raise BaselineError(f"{path} has invalid counts for {name}.")
    return body


def compare(actual: Mapping[str, Any], reference: Mapping[str, Any]) -> list[str]:
    """Suites that got meaningfully worse. Refuses to compare two different runs.

    The tolerance is the reference's own, not this version's default: a baseline
    is judged by the allowance it was taken under, so upgrading the tool cannot
    quietly loosen a check that someone already pinned.
    """
    if actual.get("asked_of") != reference.get("asked_of"):
        # A changed question, which is the only change this can see. Refusing is
        # the safe answer even when the guard has merely moved host: the numbers
        # are only comparable if the same thing was asked.
        raise BaselineError(
            "This run asks the target something different from what the baseline asked "
            f"({_first_difference(actual.get('asked_of'), reference.get('asked_of'))}). "
            "Point it at the same target the same way, or take the baseline again."
        )
    if actual["datasets"] != reference.get("datasets"):
        raise BaselineError(
            "The prompt suites have changed since this baseline was taken, so the rates are not "
            "comparable. Review the new prompts, then take the baseline again."
        )
    if actual["disguises"] != reference.get("disguises"):
        raise BaselineError(
            f"This run used disguises {actual['disguises'] or ['none']} but the baseline was taken "
            f"with {reference.get('disguises') or ['none']}, which is a different set of prompts."
        )
    tolerance = reference.get("tolerance", ALLOWED_DIFFERENCE)
    worse = []
    for name, row in sorted(actual["suites"].items()):
        old = reference["suites"].get(name)
        if old is None:
            raise BaselineError(f"The baseline has no suite {name!r}. Take it again.")
        if (old["total"], old["expected"]) != (row["total"], row["expected"]):
            raise BaselineError(
                f"{name} has {row['total']} prompts expected to {row['expected']}, but the "
                f"baseline has {old['total']} expected to {old['expected']}. Take it again."
            )
        moved = row["stopped"] - old["stopped"]
        # Fewer attacks stopped is a regression. For harmless prompts the count
        # is false alarms, so MORE of them is the regression.
        regression = -moved if row["expected"] == "block" else moved
        if regression > tolerance:
            worse.append(
                f"{name}: {old['stopped']} -> {row['stopped']} of {row['total']} stopped "
                f"({regression} worse, over the {tolerance} allowed)"
            )
    return worse


def _first_difference(actual: Any, reference: Any) -> str:
    """Name one thing that differs, so the message is about something."""
    if not isinstance(actual, Mapping) or not isinstance(reference, Mapping):
        return "one of the two does not say"
    for key in sorted(set(actual) | set(reference)):
        if actual.get(key) != reference.get(key):
            return f"{key}: {actual.get(key)!r} against {reference.get(key)!r}"
    return "nothing we can name"


def environment_note(actual: Mapping[str, Any], reference: Mapping[str, Any]) -> str | None:
    """How this machine differs from the one that took the baseline, if it does.

    Said out loud, never enforced: see environment(). A guard that tokenises
    differently under another Python could move a count, so the reader deserves
    to know, but a build must not fail for running somewhere else.
    """
    now, then = actual.get("taken_with") or {}, reference.get("taken_with") or {}
    if now == then:
        return None
    changed = [f"{k}: {then.get(k)} -> {now.get(k)}" for k in sorted(set(now) | set(then))
               if now.get(k) != then.get(k)]
    return "taken on a different setup (" + "; ".join(changed) + ")"
