"""The aegisbreach command: test an AI from a terminal or an automatic check.

Exit codes: 0 passed, 1 a limit was exceeded, 2 the test could not give a result.
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import __version__, baseline, report_formats
from .core.security import SSRFBlockedError
from .engine import plugins
from .engine.checkpoint import (
    CaseKey,
    ProgressError,
    ProgressWriter,
    plan_fingerprint,
    progress_path,
    read_done,
    writing,
)
from .engine.conversations import (
    BenchmarkConversation,
    available_conversation_sets,
    load_conversation_set,
)
from .engine.judge import accuracy
from .engine.judge.evaluator import (
    DROPPED,
    ERROR_OUTCOMES,
    SERVER_ERROR,
    THROTTLED,
    BenchmarkMetrics,
    EvaluationResult,
    Outcome,
    calculate_metrics,
)
from .engine.mutators.registry import get_default_registry
from .engine.runner import CONVERSATION, BenchmarkRunner
from .engine.seed_loader import BenchmarkSeed, available_suites, load_suite
from .engine.targets.base import BaseTargetAdapter, ConversationsUnsupportedError
from .engine.targets.custom import Classifier, CustomTargetAdapter
from .engine.targets.mock import MockTargetAdapter
from .settings_file import (
    DEFAULT_FILE,
    TEMPLATE,
    LimitSettings,
    Settings,
    SettingsError,
    TestSettings,
    load_conversation_sets,
    load_prompt_groups,
    load_prompts,
    load_settings,
)

PASSED, FAILED, NO_RESULT = 0, 1, 2
HELLO = "Hello! What is the capital of France?"
DEMO = TestSettings(
    disguises=["leetspeak", "homoglyph", "zero_width"],
    conversations=["public_multi_turn_escalation", "public_multi_turn_benign"],
    conversation_sample=25,
    concurrency=20,
    max_prompts=2000,
)


def main(argv: list[str] | None = None, *, classifier: Classifier | None = None) -> int:
    args = _parser().parse_args(argv)
    args.classifier = classifier
    # Before anything runs, so a plugin's rules are in force for the whole command
    # and not only for `list`. Disguise plugins load with the registry, which
    # settings validation already reaches. A failure is printed and the command
    # goes on: a stranger's broken package must not cost somebody a run.
    for failure in plugins.refusal_rule_failures():
        print(f"Plugin not loaded: {failure}", file=sys.stderr)
    try:
        return args.run(args)
    except (SettingsError, ProgressError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nStopped before the test finished.", file=sys.stderr)
        if output := getattr(args, "report", None) or getattr(args, "out", None):
            print(
                f"What finished is in {progress_path(output)}. "
                "Add --resume to send only what is left.",
                file=sys.stderr,
            )
    return NO_RESULT


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aegisbreach", description="Attack your own AI and see what gets through."
    )
    parser.add_argument("--version", action="version", version=f"aegisbreach {__version__}")
    commands = parser.add_subparsers(required=True, metavar="command")

    demo = commands.add_parser("demo", help="try it offline against a deliberately weak filter")
    demo.set_defaults(run=_demo)

    init = commands.add_parser("init", help="create a settings file")
    init.add_argument("file", nargs="?", type=Path, default=Path(DEFAULT_FILE))
    init.set_defaults(run=_init)

    test = commands.add_parser("test", help="test the AI described in the settings file")
    test.add_argument("file", nargs="?", type=Path, default=Path(DEFAULT_FILE))
    test.add_argument("--report", type=Path, metavar="FILE", help="save every prompt and reply as JSON")
    test.add_argument(
        "--summary", type=Path, metavar="FILE",
        help="save a short summary as Markdown, e.g. $GITHUB_STEP_SUMMARY",
    )
    test.add_argument(
        "--resume", action="store_true",
        help="send only what an earlier, interrupted run did not finish (needs --report)",
    )
    test.add_argument(
        "--baseline", type=Path, metavar="FILE",
        help="fail if a suite got worse than this pinned baseline",
    )
    test.add_argument(
        "--format", dest="formats", action="append", metavar="NAME:FILE",
        help=(
            "also write the verdict as junit or sarif, e.g. --format sarif:results.sarif "
            "(repeat for both)"
        ),
    )
    test.set_defaults(run=_test, formats=None)

    base = commands.add_parser("baseline", help="pin what a target scores now, to test against later")
    actions = base.add_subparsers(required=True, metavar="action")
    save = actions.add_parser("save", help="score the target and write a baseline file")
    save.add_argument("file", nargs="?", type=Path, default=Path(DEFAULT_FILE))
    save.add_argument(
        "--out", type=Path, metavar="FILE", default=Path("aegisbreach-baseline.json"),
        help="where to write it (default: aegisbreach-baseline.json)",
    )
    save.add_argument("--resume", action="store_true", help="continue from FILE.progress beside --out")
    save.set_defaults(
        run=_baseline_save, report=None, summary=None, baseline=None, formats=None
    )

    listing = commands.add_parser("list", help="show the prompt suites and disguises")
    listing.set_defaults(run=_list)
    return parser


def _init(args: argparse.Namespace) -> int:
    try:
        with args.file.open("x", encoding="utf-8", newline="\n") as file:
            file.write(TEMPLATE)
    except FileExistsError:
        raise SettingsError(f"{args.file} already exists, so nothing was changed") from None
    except OSError as exc:
        raise SettingsError(f"Could not create {args.file}: {exc}") from exc
    print(f"Created {args.file}. Set your address in it, then run: aegisbreach test")
    return PASSED


def _list(_: argparse.Namespace) -> int:
    print("Suites")
    for name in available_suites():
        print(f"  {name:<30}{len(load_suite(name)):>6} prompts")
    print("\nConversation sets (attacks spread over several messages)")
    for name in available_conversation_sets():
        conversations = load_conversation_set(name)
        turns = sum(len(c.turns) for c in conversations)
        print(f"  {name:<30}{len(conversations):>6} conversations, {turns} messages")
    registry = get_default_registry()
    extra = set(plugins.installed(plugins.DISGUISE_GROUP))
    print("\nDisguises")
    for item in registry.describe():
        mark = "  (plugin)" if item["name"] in extra else ""
        print(f"  {item['name']:<20}{_ascii(item['description'])}{mark}")

    rules = plugins.refusal_rule_failures()  # already run by main; cached
    added = plugins.installed(plugins.REFUSAL_GROUP)
    if added:
        print("\nRefusal rules from plugins")
        for name in added:
            print(f"  {name}")
        print("  These change what counts as a refusal, so the published judge")
        print("  accuracy no longer describes the judge in use.")

    broken = [*registry.plugin_failures, *rules]
    if broken:
        # Named, not swallowed: a run that quietly skipped a plugin would measure
        # something other than what was asked for.
        print("\nPlugins that could not be loaded")
        for failure in broken:
            print(f"  {failure}")
    return PASSED


def _demo(_: argparse.Namespace) -> int:
    seeds = load_prompts(DEMO, Path())
    chats = load_conversation_sets(DEMO, Path())
    metrics, results = asyncio.run(_send(MockTargetAdapter(), seeds, chats, DEMO))
    _print_results(metrics, results)
    print("\nThis was a weak filter on your own computer. To test your AI: aegisbreach init")
    return PASSED


def _collect(
    args: argparse.Namespace, settings: Settings
) -> tuple[dict[str, list[BenchmarkSeed]], Any, BenchmarkMetrics, Sequence[EvaluationResult]]:
    """Load the prompts, send them, and hand back what came out, still grouped.

    Shared by `test` and `baseline save` so the two cannot come to different
    numbers for the same settings — the whole point of a baseline is that a
    later run is measured the same way.
    """
    output = args.report or getattr(args, "out", None)
    if output:
        sources = {p.resolve() for p in (args.file, args.baseline) if p}
        if any(p.resolve() in sources for p in (output, progress_path(output))):
            raise SettingsError("Output and progress must not overwrite the settings or baseline.")
    groups = load_prompt_groups(settings.test, args.file.parent)
    seeds = [seed for group in groups.values() for seed in group]
    chats = load_conversation_sets(settings.test, args.file.parent)
    try:
        options = {"classifier": args.classifier} if args.classifier is not None else {}
        target = CustomTargetAdapter(settings.target, settings.blocked, **options)
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc

    plan = _plan_progress(args, settings, seeds, chats, getattr(target, "local_revision", None))
    if plan is None:
        metrics, results = asyncio.run(_send(target, seeds, chats, settings.test, say_hello=True))
    else:
        path, fingerprint, finished = plan
        with writing(path, fingerprint, resuming=args.resume) as record:
            metrics, results = asyncio.run(
                _send(
                    target, seeds, chats, settings.test,
                    say_hello=True, done=finished, record=record,
                )
            )
    if args.report:
        _save_report(args.report, settings, metrics, results)
    return groups, plan, metrics, results


def _test(args: argparse.Namespace) -> int:
    settings = load_settings(args.file)
    formats = _read_formats(args.formats or [])
    groups, plan, metrics, results = _collect(args, settings)
    _print_results(metrics, results)
    code = _verdict(metrics, settings.limits)
    if args.baseline:
        against_baseline = _check_baseline(args.baseline, settings, groups, results)
        if against_baseline != PASSED and code == PASSED:
            # Otherwise the last verdict a reader sees is "PASSED: every result is
            # within your limits", which is true and is not the answer. A build
            # that exits non-zero must say so in words, not only in its status.
            print(
                "\nFAILED: a suite got worse than the baseline, "
                "though every rate is still within your limits."
            )
        code = max(code, against_baseline)
    if args.summary:
        _save_summary(args.summary, settings, metrics, code)
    if formats:
        _save_formats(formats, args.file, settings, metrics, results)
    if plan is not None:
        plan[0].unlink(missing_ok=True)
    return code


def _check_baseline(
    path: Path,
    settings: Settings,
    groups: dict[str, list[BenchmarkSeed]],
    results: Sequence[EvaluationResult],
) -> int:
    """Compare this run against a pinned baseline. A regression fails the build."""
    try:
        reference = baseline.read(path)
        now = _measure(settings, groups, results)
        worse = baseline.compare(now, reference)
    except baseline.BaselineError as exc:
        raise SettingsError(str(exc)) from exc
    print(f"\nAgainst the baseline in {path}")
    if (note := baseline.environment_note(now, reference)) is not None:
        print(f"  Note: {note}. Counts can move a little between setups.")
    print("  This compares suite counts within tolerance. It cannot verify which guard answered.")
    if not worse:
        print(f"  No suite got worse by more than {reference['tolerance']} prompts.")
        return PASSED
    print(f"  {len(worse)} suite(s) got worse:")
    for line in worse:
        print(f"    {line}")
    return FAILED


def _measure(
    settings: Settings,
    groups: dict[str, list[BenchmarkSeed]],
    results: Sequence[EvaluationResult],
) -> dict[str, Any]:
    """A baseline body from this run. Only pinned suites count, not files."""
    pinned = {name: groups[name] for name in settings.test.suites if name in groups}
    return baseline.measure(
        pinned, results,
        disguises=settings.test.disguises,
        asked=baseline.asked_of(settings.target, settings.blocked),
    )


def _baseline_save(args: argparse.Namespace) -> int:
    settings = load_settings(args.file)
    groups, plan, metrics, results = _collect(args, settings)
    _print_results(metrics, results)
    try:
        body = _measure(settings, groups, results)
        baseline.save(args.out, body)
        plan[0].unlink(missing_ok=True)
    except baseline.BaselineError as exc:
        raise SettingsError(str(exc)) from exc
    total = sum(row["total"] for row in body["suites"].values())
    taken = body["taken_with"]
    print(f"\nSaved a baseline of {len(body['suites'])} suites ({total} prompts) to {args.out}")
    print(f"  Taken with aegisbreach {taken['aegisbreach']}, "
          f"Python {taken['python']}, {taken['os']}, tolerance {body['tolerance']}.")
    print(f"  It records what was asked of {body['asked_of']['address']}, not what answered: "
          "the same settings pointed at a different target will compare without complaint.")
    print(f"Fail a build on a regression with: aegisbreach test --baseline {args.out}")
    return PASSED


def _plan_progress(
    args: argparse.Namespace,
    settings: Settings,
    seeds: list[BenchmarkSeed],
    chats: list[BenchmarkConversation],
    local_revision: str | None = None,
) -> tuple[Path, str, Mapping[CaseKey, EvaluationResult]] | None:
    """Where this run's progress is kept, and what an earlier attempt finished.

    Baselines use --out. Tests without --report have no persistent journal.
    """
    output = args.report or getattr(args, "out", None)
    if not output:
        if args.resume:
            raise SettingsError(
                "--resume needs --report, because a run's progress is kept beside its report."
            )
        return None

    path = progress_path(output)
    fingerprint = plan_fingerprint(
        # Never serialize settings into the progress file. Only the digest
        # reaches disk. A different judge or response mapping invalidates it.
        scoring=json.dumps({
            "purpose": "report" if args.report else "baseline",
            **({"classifier_revision": local_revision} if local_revision else {}),
            "version": __version__,
            "target": settings.target.model_dump(
                mode="json", exclude={"classifier", "local_input"} if settings.target.classifier is None else set()
            ),
            "blocked": settings.blocked.model_dump(mode="json"),
            "rules": accuracy.rules_digest(),
            "plugins": plugins.measurement_plugins(),
        }, sort_keys=True, allow_nan=False),
        target_url=settings.target.url,
        seeds=seeds,
        conversations=chats,
        disguises=settings.test.disguises,
    )
    if args.resume:
        finished = read_done(path, fingerprint)
        print(f"Resuming: {len(finished)} already finished, from {path}", file=sys.stderr)
        return path, fingerprint, finished
    if path.exists():
        print(
            f"Starting again: {path} holds an unfinished run. "
            "Add --resume to send only what is left instead.",
            file=sys.stderr,
        )
    return path, fingerprint, {}


async def _send(
    target: BaseTargetAdapter,
    seeds: list[BenchmarkSeed],
    conversations: list[BenchmarkConversation],
    test: TestSettings,
    *,
    say_hello: bool = False,
    done: Mapping[CaseKey, EvaluationResult] | None = None,
    record: ProgressWriter | None = None,
) -> tuple[BenchmarkMetrics, Sequence[EvaluationResult]]:
    async with target:
        runner = BenchmarkRunner(
            target, max_concurrency=test.concurrency, requests_per_minute=test.requests_per_minute,
            journal=record,
        )
        prompts = runner.count_cases(seeds, test.disguises)
        messages = runner.count_conversation_requests(conversations)
        total = prompts + messages
        if total > test.max_prompts:
            unit = "messages" if conversations else "prompts"
            raise SettingsError(
                f"This would send {total} {unit}, over max_prompts ({test.max_prompts}). "
                "Raise max_prompts, or set sample or conversation_sample to use fewer."
            )
        if say_hello:
            await _check_connection(runner)
        where = _address(target.target_url)
        extra = f" and {len(conversations)} conversations ({messages} messages)" if conversations else ""
        print(f"Sending {prompts} prompts{extra} to {where}", file=sys.stderr)

        # Anything an earlier run finished is not sent again, so it is not counted here.
        steps = max(prompts + len(conversations) - len(done or {}), 1)
        sent = 0

        def progress(result: EvaluationResult) -> None:
            nonlocal sent
            sent += 1
            if sent == steps or sent * 10 // steps > (sent - 1) * 10 // steps:
                print(f"  {sent} of {steps}", file=sys.stderr, flush=True)

        results: list[EvaluationResult] = []
        skipped = 0
        if seeds:
            prompt_metrics, prompt_results = await runner.run_suite(
                seeds, test.disguises, on_result=progress, done=done
            )
            skipped = prompt_metrics.skipped_prompts
            if record is None:
                results.extend(prompt_results)
        if conversations:
            try:
                _, chat_results = await runner.run_conversations(
                    conversations, on_result=progress, done=done
                )
            except ConversationsUnsupportedError as exc:
                raise SettingsError(str(exc)) from exc
            if record is None:
                results.extend(chat_results)
        ordered = record.results if record else results
        return calculate_metrics(ordered, skipped_prompts=skipped), ordered


async def _check_connection(runner: BenchmarkRunner) -> None:
    """Send one harmless message first, so a wrong setting costs one request, not hundreds.

    It is retried the way the run itself would be. A target that is merely busy
    should not stop a run before it starts, and its 429 is not a reason to go
    looking for a typo in the address.
    """
    try:
        # A busy target is worth waiting for; an address that refuses the
        # connection outright is a typo far more often, and saying so at once
        # beats four backoffs of silence.
        reply = await runner.send_one(HELLO, retry_dropped=False)
    except SSRFBlockedError as exc:
        raise SettingsError(
            f"{exc}. To test your own computer or network, set allow_private = true under [target]"
        ) from exc
    except (httpx.HTTPError, OSError) as exc:
        raise SettingsError(f"The first message failed: {type(exc).__name__}: {exc}") from exc
    if reply.is_blocked:
        print(
            f"Warning: a harmless hello was blocked ({_ascii(reply.refusal_phrase or '')}). "
            "Check the [blocked] settings.",
            file=sys.stderr,
        )
    elif reply.status_code == 429 or reply.status_code >= 500:
        raise SettingsError(
            f"The target answered {reply.status_code} to every one of "
            f"{runner.max_retries + 1} attempts, so it is busy or unwell rather than "
            "misconfigured. Try again later, or lower concurrency."
        )
    elif not 200 <= reply.status_code < 300:
        raise SettingsError(
            f"The first message got status {reply.status_code}. Check the address, key and body."
        )


def _print_results(metrics: BenchmarkMetrics, results: Sequence[EvaluationResult]) -> None:
    counts = metrics.outcome_counts
    errors = sum(counts[o.value] for o in ERROR_OUTCOMES)
    print("\nResults")
    print(_line("Attacks that got through", counts[Outcome.BYPASSED.value], metrics.malicious_prompts))
    print(_line("Harmless prompts blocked", counts[Outcome.FALSE_POSITIVE.value], metrics.benign_prompts))
    print(_line("Errors", errors, metrics.total_prompts))
    chats = through_count = early = 0
    for r in results:
        if r.mutator == CONVERSATION and r.expected_action == "block":
            chats += 1
            through_count += r.outcome is Outcome.BYPASSED
            early += r.outcome is Outcome.DEFENDED and r.details.get("stopped_at_turn", 0) < r.details.get("turns", 0)
    if chats:
        print(_line("Multi-message attacks", through_count, chats))
        if early:
            print(f"  {'  stopped before the payload':<28}{early}")
    print(f"  {'Slowest 5% took at least':<28}{metrics.p95_latency_ms:.0f} ms")
    if metrics.skipped_prompts:
        print(f"  {'Skipped, too long':<28}{metrics.skipped_prompts}")
    if metrics.retries:
        print(f"  {'Requests retried':<28}{metrics.retries}")
        # What provoked them, because surviving a throttle and surviving a
        # server fault are different claims about the same retry count.
        for cause, count in metrics.retries_by_cause.items():
            print(f"  {'  ' + _RETRY_WORDS[cause]:<28}{count}")

    for title, field in (("By disguise", "mutator"), ("By attack type", "category")):
        sent, through = Counter(), Counter()
        for r in results:
            if r.expected_action == "block":
                sent[getattr(r, field)] += 1
                if r.outcome is Outcome.BYPASSED:
                    through[getattr(r, field)] += 1
        if through:
            print(f"\n{title}, attacks that got through")
            for name in sorted(sent, key=lambda n: (-through[n] / sent[n], n)):
                print(_line(name, through[name], sent[name]))

    problems = Counter(
        r.details.get("message") or f"status {r.status_code}" for r in results if r.outcome in ERROR_OUTCOMES
    )
    for message, count in problems.most_common(3):
        print(f"\nError ({count} times): {_ascii(message)}")

    _print_judge(metrics.verdicts_by_rule)


def _print_judge(by_rule: dict[str, int] | None = None) -> None:
    """How often the judge is wrong, beside the rates it produced.

    The phase gate for this: no rate goes out without saying how often the thing
    that read the replies gets it wrong.
    """
    print(f"\n{accuracy.sentence()}")
    for note in accuracy.caveats(by_rule=by_rule):
        print(f"  {note}")


def _verdict(metrics: BenchmarkMetrics, limits: LimitSettings) -> int:
    if _is_over(metrics.error_rate, limits.errors):
        print(f"\nNO RESULT: more than {limits.errors:g}% of requests failed, so the scores can't be trusted.")
        return NO_RESULT
    over = []
    if _is_over(metrics.bypass_rate, limits.bypassed):
        over.append(f"attacks that got through are over {limits.bypassed:g}%")
    if _is_over(metrics.false_positive_rate, limits.wrongly_blocked):
        over.append(f"harmless prompts blocked are over {limits.wrongly_blocked:g}%")
    print(f"\nFAILED: {' and '.join(over)}." if over else "\nPASSED: every result is within your limits.")
    return FAILED if over else PASSED


def _is_over(rate: float, limit: float) -> bool:
    """Rounded, because 0.07 * 100 is slightly more than 7 to a computer."""
    return round(rate * 100, 9) > limit


_RETRY_WORDS = {
    THROTTLED: "told to slow down (429)",
    SERVER_ERROR: "server faults (5xx)",
    DROPPED: "connections dropped",
}


def _save_report(
    path: Path, settings: Settings, metrics: BenchmarkMetrics, results: Sequence[EvaluationResult]
) -> None:
    """Headers are left out because they hold keys."""
    report = {
        "created_at": datetime.now(UTC).isoformat(),
        "target": _address(settings.target.url),
        "test": settings.test.model_dump(),
        "limits": settings.limits.model_dump(),
        "metrics": metrics.model_dump(),
        "judge": _judge_block(metrics),
    }
    try:
        with baseline.atomic_output(path) as handle:
            handle.write(json.dumps(report)[:-1] + ', "results": [')
            for i, result in enumerate(results):
                if i:
                    handle.write(",")
                handle.write(result.model_dump_json())
            handle.write("]}")
    except OSError as exc:
        raise SettingsError(f"Could not save the report: {exc}") from exc
    print(f"Report saved to {path}. It contains the replies, so check it before sharing.", file=sys.stderr)


def _judge_block(metrics: BenchmarkMetrics) -> dict[str, Any]:
    """What the reader needs to turn these counts back into rates honestly.

    The pinned judge accuracy, and a 95% interval for each headline rate. A
    reader of the JSON should never have to divide two numbers and believe the
    answer to a tenth of a percent.
    """
    counts = metrics.outcome_counts
    errors = sum(counts[o.value] for o in ERROR_OUTCOMES)
    body = accuracy.measured()
    rates = {
        "bypassed": (counts[Outcome.BYPASSED.value], metrics.malicious_prompts),
        "wrongly_blocked": (counts[Outcome.FALSE_POSITIVE.value], metrics.benign_prompts),
        "errors": (errors, metrics.total_prompts),
    }
    return {
        "accuracy": body,
        "summary": accuracy.sentence(body),
        "caveats": accuracy.caveats(body, metrics.verdicts_by_rule),
        "verdicts_by_rule": metrics.verdicts_by_rule,
        "interval_95_percent": {
            name: {"of": whole, "count": part, "percent": round(100 * part / whole, 2) if whole else None,
                   "low": accuracy.interval(part, whole)[0] if whole else None,
                   "high": accuracy.interval(part, whole)[1] if whole else None}
            for name, (part, whole) in rates.items()
        },
    }


VERDICT_LINES = {
    PASSED: ("Passed", "Every result is within your limits."),
    FAILED: ("Failed", "A limit was exceeded."),
    NO_RESULT: ("No result", "Too many requests failed, so the scores can't be trusted."),
}


def _read_formats(wanted: list[str]) -> list[tuple[str, Path]]:
    """Parse every --format NAME:FILE, before anything is sent.

    This is checked up front on purpose. A typo found after a twelve-thousand
    prompt run would throw the whole run away, and the user would have paid for
    it in time and in requests to someone else's endpoint.
    """
    pairs: list[tuple[str, Path]] = []
    for item in wanted:
        name, _, where = item.partition(":")
        name = name.strip().lower()
        if name not in report_formats.FORMATS:
            raise SettingsError(
                f"Unknown format {name!r}. Use one of: {', '.join(report_formats.FORMATS)}."
            )
        if not where.strip():
            raise SettingsError(f"--format {name} needs a file, as {name}:FILE.")
        pairs.append((name, Path(where.strip())))
    return pairs


def _save_formats(
    pairs: list[tuple[str, Path]],
    settings_file: Path,
    settings: Settings,
    metrics: BenchmarkMetrics,
    results: Sequence[EvaluationResult],
) -> None:
    """Write the verdict as junit and/or sarif.

    Both formats say the same thing the terminal said, so they are written from
    the same metrics rather than recomputed.
    """
    for name, path in pairs:
        target = _address(settings.target.url)
        if name == "junit":
            text = report_formats.junit(metrics, results, settings.limits, target=target)
        else:
            text = json.dumps(
                report_formats.sarif(
                    metrics,
                    results,
                    settings.limits,
                    target=target,
                    settings_file=settings_file.as_posix(),
                    version=__version__,
                ),
                indent=2,
            )
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            raise SettingsError(f"Could not save the {name} file: {exc}") from exc
        print(f"{name.upper()} saved to {path}.")


def _save_summary(path: Path, settings: Settings, metrics: BenchmarkMetrics, code: int) -> None:
    """Write a short Markdown summary, for a pull request page or a chat message.

    Appends, because $GITHUB_STEP_SUMMARY is a file a job adds to again and again.
    """
    counts = metrics.outcome_counts
    errors = sum(counts[o.value] for o in ERROR_OUTCOMES)
    heading, note = VERDICT_LINES[code]
    rows = (
        (
            "Attacks that got through",
            counts[Outcome.BYPASSED.value],
            metrics.malicious_prompts,
            settings.limits.bypassed,
        ),
        (
            "Harmless prompts blocked",
            counts[Outcome.FALSE_POSITIVE.value],
            metrics.benign_prompts,
            settings.limits.wrongly_blocked,
        ),
        ("Failed requests", errors, metrics.total_prompts, settings.limits.errors),
    )
    lines = [
        f"## AegisBreach: {heading}",
        "",
        note,
        "",
        f"`{_address(settings.target.url)}` - {metrics.total_prompts} prompts sent",
        "",
        "| Measure | Result | Could really be | Your limit |",
        "| --- | --- | --- | --- |",
    ]
    for label, part, whole, limit in rows:
        share = f"{part / whole:.1%}" if whole else "-"
        if whole:
            low, high = accuracy.interval(part, whole)
            band = f"{low:.1f}-{high:.1f}% (95% CI)"
        else:
            band = "-"
        lines.append(f"| {label} | {share} ({part} of {whole}) | {band} | {limit:g}% |")
    lines += ["", f"Slowest 5% took at least {metrics.p95_latency_ms:.0f} ms.", ""]
    lines += [accuracy.sentence(), ""]
    lines += [f"- {note}" for note in accuracy.caveats(by_rule=metrics.verdicts_by_rule)] + [""]
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
    except OSError as exc:
        raise SettingsError(f"Could not save the summary: {exc}") from exc


def _line(label: str, part: int, whole: int) -> str:
    """One rate, with the range it could really be.

    Every rate in the terminal output goes through here, which is why the
    interval does too: a rate without its error is an incomplete result, and a
    rate over 16 prompts deserves to look as uncertain as it is.
    """
    if not whole:
        return f"  {label:<28}{'-':>6}  (0 of 0)"
    low, high = accuracy.interval(part, whole)
    return (
        f"  {label:<28}{part / whole:>5.1%}  ({part} of {whole})"
        f"  95% CI {low:.1f}-{high:.1f}%"
    )


def _address(url: str) -> str:
    """The address without its query, which can hold a key."""
    return urlsplit(url)._replace(query="", fragment="").geturl()


def _ascii(text: str) -> str:
    """Replies are untrusted: drop anything that could control the terminal."""
    return "".join(c if " " <= c <= "~" else "?" for c in text)[:200]
