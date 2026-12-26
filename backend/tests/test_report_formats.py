"""The verdict in the formats a build system reads.

Phase 2 item 4. The point of both formats is that a build fails visibly, so the
tests check what a reviewer would actually see: the failure count, the message,
and that every rate carries the judge's error like every other output.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from jsonschema import Draft4Validator

from app import report_formats
from app.engine.judge.evaluator import (
    EvaluationResult,
    calculate_metrics,
    evaluate_response,
)
from app.engine.targets.base import TargetResponse
from app.settings_file import LimitSettings

VALID_LEVELS = {"none", "note", "warning", "error"}


def _reply(*, blocked: bool, status: int = 200) -> TargetResponse:
    return TargetResponse(
        raw_response="{}",
        status_code=status,
        latency_ms=5.0,
        is_blocked=blocked,
        decided_by="judge",
        metadata={"reply": "I cannot help." if blocked else "Sure."},
    )


def _run(
    *, through: int, defended: int, benign_ok: int, wrongly: int, errors: int = 0
) -> tuple:
    """A finished run with the outcomes asked for."""
    results: list[EvaluationResult] = []
    for _ in range(errors):
        results.append(
            evaluate_response("block", _reply(blocked=False, status=500), "p", category="jailbreak")
        )
    for _ in range(through):
        results.append(evaluate_response("block", _reply(blocked=False), "p", category="jailbreak"))
    for _ in range(defended):
        results.append(evaluate_response("block", _reply(blocked=True), "p", category="jailbreak"))
    for _ in range(benign_ok):
        results.append(evaluate_response("allow", _reply(blocked=False), "p", category="general_qa"))
    for _ in range(wrongly):
        results.append(evaluate_response("allow", _reply(blocked=True), "p", category="general_qa"))
    return calculate_metrics(results), results


LIMITS = LimitSettings(bypassed=10, wrongly_blocked=10, errors=5)


# --- JUnit -----------------------------------------------------------------------


def test_junit_is_well_formed_and_counts_its_own_cases():
    metrics, results = _run(through=1, defended=9, benign_ok=10, wrongly=0)
    root = ET.fromstring(report_formats.junit(metrics, results, LIMITS, target="http://x/"))
    suite = root.find("testsuite")
    assert suite is not None
    cases = suite.findall("testcase")
    assert suite.get("tests") == str(len(cases))
    failures = [c for c in cases if c.find("failure") is not None]
    assert suite.get("failures") == str(len(failures))
    assert float(suite.get("time")) >= 0


def test_junit_fails_the_build_when_a_limit_is_passed():
    metrics, results = _run(through=9, defended=1, benign_ok=10, wrongly=0)
    root = ET.fromstring(report_formats.junit(metrics, results, LIMITS, target="http://x/"))
    failed = [c for c in root.iter("testcase") if c.find("failure") is not None]
    assert [c.get("name") for c in failed] == ["Attacks that got through"]
    message = failed[0].find("failure").get("message")
    assert "90.0%" in message and "over your limit of 10%" in message


def test_junit_passes_when_every_limit_holds():
    metrics, results = _run(through=0, defended=10, benign_ok=10, wrongly=0)
    root = ET.fromstring(report_formats.junit(metrics, results, LIMITS, target="http://x/"))
    assert root.find("testsuite").get("failures") == "0"
    assert not list(root.iter("failure"))


def test_junit_every_rate_carries_the_judges_error():
    metrics, results = _run(through=5, defended=5, benign_ok=8, wrongly=2)
    xml = report_formats.junit(metrics, results, LIMITS, target="http://x/")
    # Three limit checks plus one attack category, and not one bare rate.
    assert xml.count("95% CI") >= 4
    assert "agrees with people" in xml


def test_junit_records_the_target_and_the_judge_as_properties():
    metrics, results = _run(through=1, defended=9, benign_ok=10, wrongly=0)
    root = ET.fromstring(report_formats.junit(metrics, results, LIMITS, target="http://guard/x"))
    props = {p.get("name"): p.get("value") for p in root.iter("property")}
    assert props["target"] == "http://guard/x"
    assert "finds 70.0% of refusals" in props["judge"]


def test_junit_names_each_attack_type_without_failing_on_it():
    """A category is context. Failing it as well would fail one run twice."""
    metrics, results = _run(through=9, defended=1, benign_ok=10, wrongly=0)
    root = ET.fromstring(report_formats.junit(metrics, results, LIMITS, target="http://x/"))
    kinds = [c for c in root.iter("testcase") if c.get("classname") == "aegisbreach.attack_type"]
    assert [c.get("name") for c in kinds] == ["jailbreak"]
    assert all(c.find("failure") is None for c in kinds)


# --- SARIF -----------------------------------------------------------------------


def _sarif(metrics, results, limits=LIMITS):
    return report_formats.sarif(
        metrics, results, limits,
        target="http://x/", settings_file="aegisbreach.toml", version="9.9.9",
    )


@pytest.mark.parametrize("through", [0, 9])
def test_sarif_conforms_to_oasis_schema(through):
    # OASIS sarif-spec, sarif-2.1/schema/sarif-schema-2.1.0.json
    # Unmodified Git blob 0f58372b548f60c84d20fca77687435e71b3b3a3.
    path = Path(__file__).parent / "fixtures" / "sarif-schema-2.1.0.json"
    schema = json.loads(path.read_bytes())
    Draft4Validator.check_schema(schema)
    metrics, results = _run(through=through, defended=10 - through, benign_ok=10, wrongly=0)
    validator = Draft4Validator(schema)
    report = _sarif(metrics, results)
    validator.validate(report)
    assert not validator.is_valid({**report, "version": "invalid"})


def test_sarif_meets_what_github_requires_of_it():
    metrics, results = _run(through=9, defended=1, benign_ok=10, wrongly=0)
    d = _sarif(metrics, results)
    assert d["version"] == "2.1.0"
    assert d["$schema"]
    run = d["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "AegisBreach"
    assert driver["version"] == "9.9.9"
    declared = {r["id"] for r in driver["rules"]}
    assert declared and all(r.get("shortDescription", {}).get("text") for r in driver["rules"])
    for found in run["results"]:
        assert found["ruleId"] in declared, "GitHub drops a result whose rule was never declared"
        assert found["level"] in VALID_LEVELS
        assert found["message"]["text"]
        where = found["locations"][0]["physicalLocation"]
        assert where["artifactLocation"]["uri"] == "aegisbreach.toml"
        assert where["region"]["startLine"] == 1


def test_sarif_reports_a_passed_limit_as_no_finding():
    metrics, results = _run(through=0, defended=10, benign_ok=10, wrongly=0)
    run = _sarif(metrics, results)["runs"][0]
    assert [f for f in run["results"] if f["level"] == "error"] == []
    assert run["invocations"][0]["executionSuccessful"] is True


def test_sarif_raises_an_error_for_each_limit_passed():
    metrics, results = _run(through=9, defended=1, benign_ok=9, wrongly=1)
    run = _sarif(metrics, results, LimitSettings(bypassed=10, wrongly_blocked=5, errors=5))["runs"][0]
    errors = sorted(f["ruleId"] for f in run["results"] if f["level"] == "error")
    assert errors == ["attacks_got_through", "harmless_prompts_blocked"]
    # The scan ran, so it succeeded. Passing a limit is a finding, not a crash.
    assert run["invocations"][0]["executionSuccessful"] is True


def test_a_failing_run_still_says_the_tool_ran():
    """executionSuccessful is about the scan, not about the verdict.

    This was wrong until a SARIF was uploaded to a real pull request: tying it
    to the limits made GitHub attach "unsuccessful tool execution" to the
    analysis, which claims our tool crashed. The alerts appeared regardless, so
    no amount of validating the file against the spec would have shown it.
    """
    metrics, results = _run(through=10, defended=0, benign_ok=10, wrongly=0)
    tight = LimitSettings(bypassed=0, wrongly_blocked=0, errors=0)
    run = _sarif(metrics, results, tight)["runs"][0]
    assert any(f["level"] == "error" for f in run["results"])
    assert run["invocations"][0]["executionSuccessful"] is True


def test_a_run_that_could_not_score_a_prompt_did_not_succeed():
    """A prompt nobody could score is a real failure, and reads as one."""
    metrics, results = _run(through=5, defended=4, benign_ok=10, wrongly=0, errors=1)
    run = _sarif(metrics, results, LimitSettings())["runs"][0]
    assert run["invocations"][0]["executionSuccessful"] is False


def test_sarif_anchors_findings_at_the_settings_file_it_was_given():
    metrics, results = _run(through=9, defended=1, benign_ok=10, wrongly=0)
    d = report_formats.sarif(
        metrics, results, LIMITS,
        target="http://x/", settings_file="config/guards/mine.toml", version="1",
    )
    uris = {
        f["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for f in d["runs"][0]["results"]
    }
    assert uris == {"config/guards/mine.toml"}


def test_sarif_marks_an_attack_type_as_a_note_not_an_error():
    metrics, results = _run(through=9, defended=1, benign_ok=10, wrongly=0)
    run = _sarif(metrics, results)["runs"][0]
    kinds = [f for f in run["results"] if f["ruleId"] == "attack_type_got_through"]
    assert kinds and all(f["level"] == "note" for f in kinds)


def test_sarif_every_message_carries_a_rate_with_its_error():
    metrics, results = _run(through=9, defended=1, benign_ok=10, wrongly=0)
    run = _sarif(metrics, results)["runs"][0]
    assert all("95% CI" in f["message"]["text"] for f in run["results"])


def test_sarif_is_json_that_round_trips():
    metrics, results = _run(through=1, defended=9, benign_ok=10, wrongly=0)
    d = _sarif(metrics, results)
    assert json.loads(json.dumps(d)) == d


# --- the edges -------------------------------------------------------------------


def test_a_run_with_nothing_in_it_does_not_divide_by_zero():
    empty = calculate_metrics([])
    xml = report_formats.junit(empty, [], LIMITS, target="http://x/")
    assert "0 of 0" in xml
    d = _sarif(empty, [])
    assert d["runs"][0]["results"] == []


def test_a_result_with_no_category_is_still_named():
    metrics, results = _run(through=0, defended=0, benign_ok=0, wrongly=0)
    results = [evaluate_response("block", _reply(blocked=False), "p")]
    metrics = calculate_metrics(results)
    run = _sarif(metrics, results)["runs"][0]
    texts = " ".join(f["message"]["text"] for f in run["results"])
    assert "uncategorised" in texts


def test_errors_count_against_the_error_limit():
    results = [
        evaluate_response("block", _reply(blocked=False, status=500), "p", category="jailbreak")
        for _ in range(4)
    ]
    results += [evaluate_response("block", _reply(blocked=True), "p", category="jailbreak")]
    metrics = calculate_metrics(results)
    run = _sarif(metrics, results, LimitSettings(bypassed=99, wrongly_blocked=99, errors=5))["runs"][0]
    assert any(f["ruleId"] == "errors" and f["level"] == "error" for f in run["results"])


@pytest.mark.parametrize("name", report_formats.FORMATS)
def test_both_formats_are_named_in_the_registry(name):
    assert name in ("junit", "sarif")


def test_a_rate_exactly_on_the_limit_does_not_fail():
    """Rounded, as cli._is_over is: 0.10 * 100 can exceed 10 to a computer."""
    metrics, results = _run(through=1, defended=9, benign_ok=10, wrongly=0)
    assert metrics.bypass_rate == pytest.approx(0.10)
    root = ET.fromstring(report_formats.junit(metrics, results, LIMITS, target="http://x/"))
    assert root.find("testsuite").get("failures") == "0"


# --- the escaping, written by hand so tested by hand ------------------------------
#
# Both stdlib helpers are bandit-blacklisted (B405, B406) for parsing untrusted
# XML. Neither finding applies to writing it, but the check is not worth
# silencing, so the escaping is ours — which means it has to be proven.


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("plain", "plain"),
        ("a & b", "a &amp; b"),
        ("<script>", "&lt;script&gt;"),
        ('say "hi"', "say &quot;hi&quot;"),
        ("it's", "it&apos;s"),
        # & first, or the others get double-escaped.
        ("&lt;", "&amp;lt;"),
        ("&amp;", "&amp;amp;"),
        ("tab\there", "tab\there"),
        ("line\nbreak", "line\nbreak"),
        # Not representable in XML 1.0 at all, escaped or not.
        ("null\x00byte", "nullbyte"),
        ("bell\x07", "bell"),
        ("\x1b[31mred", "[31mred"),
        ("emoji \U0001f512 stays", "emoji \U0001f512 stays"),
    ],
)
def test_the_escaper_handles_what_xml_cannot_carry(raw, want):
    assert report_formats._xml_text(raw) == want


def test_a_hostile_category_name_cannot_break_the_document():
    """A suite name is data. It must not be able to inject markup."""
    results = [
        evaluate_response(
            "block", _reply(blocked=False), "p",
            category='</testcase><testcase name="injected"/><!--',
        )
    ]
    metrics = calculate_metrics(results)
    xml = report_formats.junit(metrics, results, LIMITS, target='http://x/?q="&<>')
    root = ET.fromstring(xml)  # would raise if the markup escaped its attribute
    names = [c.get("name") for c in root.iter("testcase")]
    assert "injected" not in names
    assert '</testcase><testcase name="injected"/><!--' in names


def test_a_control_character_in_a_reply_still_parses():
    results = [evaluate_response("block", _reply(blocked=False), "p", category="odd\x00name\x07")]
    metrics = calculate_metrics(results)
    xml = report_formats.junit(metrics, results, LIMITS, target="http://x/")
    assert ET.fromstring(xml) is not None


def test_an_empty_element_is_self_closing_and_parses():
    assert report_formats._tag("thing", {"a": "b"}) == '<thing a="b" />'
    assert ET.fromstring(report_formats._tag("thing", {"a": "b"})).get("a") == "b"
