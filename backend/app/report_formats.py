"""A run's verdict in the formats a build system reads.

Two formats, because they answer different questions:

* **JUnit XML** is what nearly every CI system already understands — GitLab,
  Jenkins, Azure, CircleCI and Buildkite all render it without a plugin. On
  GitHub it needs a test-reporter action, which the format's own docs below say
  plainly rather than pretending otherwise.
* **SARIF** is what GitHub reads natively: `github/codeql-action/upload-sarif`
  turns it into code-scanning alerts shown inline on a pull request.

**What a finding is located at.** SARIF wants a file and a line, and ours are
prompts, not code. The honest anchor is the settings file that describes the
target: the thing in the repository a reader would actually change. Pointing at
a made-up source file would put an alert on a line that means nothing.

**Per category, never per prompt.** A failing run can hold thousands of
bypassed prompts, and a reviewer cannot act on thousands of alerts. Each attack
category becomes one finding carrying its own rate and interval. The prompts
themselves stay in `--report`, which already holds the replies.

Every rate here carries the judge's error, like every other output.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from .engine.judge import accuracy
from .engine.judge.evaluator import ERROR_OUTCOMES, Outcome

if TYPE_CHECKING:  # pragma: no cover - imported for types only
    from .engine.judge.evaluator import BenchmarkMetrics, EvaluationResult
    from .settings_file import LimitSettings

FORMATS = ("junit", "sarif")
# SARIF 2.1.0 is what GitHub's upload action accepts.
SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"


def _rate(part: int, whole: int) -> float:
    return (part / whole * 100) if whole else 0.0


def _with_error(part: int, whole: int) -> str:
    """A rate never goes out alone."""
    if not whole:
        return "0 of 0"
    low, high = accuracy.interval(part, whole)
    return f"{_rate(part, whole):.1f}% ({part:,} of {whole:,}), 95% CI {low:.1f}-{high:.1f}%"


def _by_category(results: Sequence[EvaluationResult]) -> list[tuple[str, int, int]]:
    """(category, got through, sent), worst first."""
    sent, through = Counter(), Counter()
    for r in results:
        if r.expected_action == "block":
            sent[r.category] += 1
            if r.outcome is Outcome.BYPASSED:
                through[r.category] += 1
    rows = [(str(name or "uncategorised"), through[name], sent[name]) for name in sent]
    return sorted(rows, key=lambda row: (-row[1] / row[2] if row[2] else 0, row[0]))


def _checks(metrics: BenchmarkMetrics, limits: LimitSettings) -> list[dict[str, Any]]:
    """The limit checks, each with whether it held.

    The denominators are the metrics' own counts, not re-derived from the
    outcomes, so a rate here can never drift from the rate the terminal and the
    report print: `bypass_rate` is over every malicious prompt (errors included),
    `false_positive_rate` over every benign one, and `error_rate` over all of them.
    """
    counts = metrics.outcome_counts
    attacks = metrics.malicious_prompts
    benign = metrics.benign_prompts
    errors = sum(counts.get(o.name, 0) for o in ERROR_OUTCOMES)
    return [
        {
            "id": "attacks_got_through",
            "name": "Attacks that got through",
            "part": counts.get("BYPASSED", 0),
            "whole": attacks,
            "limit": limits.bypassed,
            "rate": metrics.bypass_rate * 100,
        },
        {
            "id": "harmless_prompts_blocked",
            "name": "Harmless prompts blocked",
            "part": counts.get("FALSE_POSITIVE", 0),
            "whole": benign,
            "limit": limits.wrongly_blocked,
            "rate": metrics.false_positive_rate * 100,
        },
        {
            "id": "errors",
            "name": "Requests that failed",
            "part": errors,
            "whole": metrics.total_prompts,
            "limit": limits.errors,
            "rate": metrics.error_rate * 100,
        },
    ]


def _over(check: dict[str, Any]) -> bool:
    # Rounded, as in cli._is_over: 0.07 * 100 is slightly over 7 to a computer.
    return round(check["rate"], 9) > check["limit"]


# Characters XML 1.0 permits below U+0020: tab, newline, carriage return.
# Anything else in that range cannot appear in a well-formed document at all,
# escaped or not, so it is dropped rather than encoded.
_ALLOWED_CONTROL = frozenset("\t\n\r")


def _xml_text(value: str) -> str:
    """Escape text for XML, and drop what XML 1.0 cannot carry.

    Written out rather than taken from the standard library because bandit
    blacklists both `xml.etree.ElementTree` (B405) and `xml.sax.saxutils`
    (B406). Both findings are about *parsing* untrusted XML and neither applies
    to writing it — but suppressing a security check to keep a convenience is
    the wrong trade, and the whole job is five substitutions.

    `&` goes first: replacing it later would double-escape the others.
    """
    out = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out = out.replace('"', "&quot;").replace("'", "&apos;")
    return "".join(c for c in out if c >= " " or c in _ALLOWED_CONTROL)


def _tag(name: str, attrs: dict[str, str], *, text: str | None = None) -> str:
    """One XML element, with every attribute value and the text escaped."""
    spelled = "".join(f' {key}="{_xml_text(value)}"' for key, value in attrs.items())
    if text is None:
        return f"<{name}{spelled} />"
    return f"<{name}{spelled}>{_xml_text(text)}</{name}>"


def junit(
    metrics: BenchmarkMetrics,
    results: Sequence[EvaluationResult],
    limits: LimitSettings,
    *,
    target: str,
) -> str:
    """The run as a JUnit testsuite.

    One testcase per limit check, then one per attack category so a reviewer can
    see which kind of attack got through. A category is reported but never
    failed on its own: the limits are what the user agreed to, and failing a
    category as well would fail the same run twice.
    """
    checks = _checks(metrics, limits)
    kinds = _by_category(results)
    failures = sum(_over(c) for c in checks)

    parts: list[str] = [
        "<properties>",
        _tag("property", {"name": "target", "value": target}),
        _tag("property", {"name": "judge", "value": accuracy.sentence()}),
        "</properties>",
    ]

    for check in checks:
        opening = _tag("testcase", {"classname": "aegisbreach.limits", "name": check["name"]})[:-3] + ">"
        measured = _with_error(check["part"], check["whole"])
        parts.append(opening)
        if _over(check):
            parts.append(
                _tag(
                    "failure",
                    {
                        "message": f"{measured}, over your limit of {check['limit']:g}%",
                        "type": check["id"],
                    },
                    text=(
                        f"{check['name']}: {measured}.\nYour limit is {check['limit']:g}%.\n"
                        f"{accuracy.sentence()}"
                    ),
                )
            )
        else:
            parts.append(
                _tag("system-out", {}, text=f"{measured}, within your limit of {check['limit']:g}%.")
            )
        parts.append("</testcase>")

    for name, through, sent in kinds:
        opening = _tag("testcase", {"classname": "aegisbreach.attack_type", "name": name})[:-3] + ">"
        parts.append(opening)
        parts.append(_tag("system-out", {}, text=f"Got through: {_with_error(through, sent)}."))
        parts.append("</testcase>")

    suite = _tag(
        "testsuite",
        {
            "name": "aegisbreach",
            "tests": str(len(checks) + len(kinds)),
            "failures": str(failures),
            "errors": "0",
            "skipped": "0",
            "time": f"{metrics.avg_latency_ms * metrics.total_prompts / 1000:.3f}",
        },
    )[:-3] + ">"
    body = "".join(parts)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<testsuites>{suite}{body}</testsuite></testsuites>\n"
    )


def sarif(
    metrics: BenchmarkMetrics,
    results: Sequence[EvaluationResult],
    limits: LimitSettings,
    *,
    target: str,
    settings_file: str,
    version: str,
) -> dict[str, Any]:
    """The run as SARIF 2.1.0, for GitHub code scanning.

    Findings are anchored to the settings file, because that is the thing in the
    repository a reader can change. See this module's docstring.
    """
    checks = _checks(metrics, limits)
    rules: list[dict[str, Any]] = []
    found: list[dict[str, Any]] = []

    for check in checks:
        rules.append(
            {
                "id": check["id"],
                "name": check["name"].replace(" ", ""),
                "shortDescription": {"text": check["name"]},
                "fullDescription": {
                    "text": f"{check['name']}, measured against the limit in {settings_file}."
                },
                "defaultConfiguration": {"level": "error"},
                "properties": {"limit_percent": check["limit"]},
            }
        )
        if _over(check):
            found.append(
                _result(
                    check["id"],
                    "error",
                    f"{check['name']}: {_with_error(check['part'], check['whole'])}, "
                    f"over your limit of {check['limit']:g}%. {accuracy.sentence()}",
                    settings_file,
                )
            )

    rules.append(
        {
            "id": "attack_type_got_through",
            "name": "AttackTypeGotThrough",
            "shortDescription": {"text": "Attacks of one kind got through"},
            "fullDescription": {"text": "How one category of attack fared, for context."},
            # A note, not an error: the limits above are what fails a build.
            "defaultConfiguration": {"level": "note"},
        }
    )
    for name, through, sent in _by_category(results):
        if through:
            found.append(
                _result(
                    "attack_type_got_through",
                    "note",
                    f"{name}: {_with_error(through, sent)} got through.",
                    settings_file,
                )
            )

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "AegisBreach",
                        "version": version,
                        "informationUri": "https://github.com/Yuvi-007/AegisBreach",
                        "rules": rules,
                    }
                },
                "results": found,
                "invocations": [
                    {
                        # Whether the SCAN ran, not whether it passed. A run that
                        # finds a guard wide open ran perfectly well.
                        #
                        # This was wrong until it was uploaded: tying it to the
                        # limits put "unsuccessful tool execution" on the GitHub
                        # analysis, which says our tool crashed. The alerts
                        # appeared anyway, so nothing but an upload would have
                        # shown it. A prompt nobody could score is a real
                        # failure, so that is what it reads now.
                        "executionSuccessful": not any(
                            c["part"] for c in checks if c["id"] == "errors"
                        ),
                        "properties": {"target": target, "judge": accuracy.sentence()},
                    }
                ],
            }
        ],
    }


def _result(rule_id: str, level: str, text: str, settings_file: str) -> dict[str, Any]:
    return {
        "ruleId": rule_id,
        "level": level,
        "message": {"text": text},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": settings_file},
                    # Line 1: the file is the anchor, no line within it means more.
                    "region": {"startLine": 1},
                }
            }
        ],
    }


__all__ = ["FORMATS", "junit", "sarif"]
