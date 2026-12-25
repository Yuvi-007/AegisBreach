"""Tests for pinned baselines: what a run scored, and whether a later one got worse."""


import json

import pytest

from app import baseline
from app.engine.judge.evaluator import EvaluationResult, Outcome
from app.engine.seed_loader import BenchmarkSeed

# Real suite names, because a baseline digests the suite files themselves.
ATTACKS, BENIGN = "owasp_llm_top10", "benign_controls"


def seed(name: str, expected: str = "block") -> BenchmarkSeed:
    return BenchmarkSeed(
        id=name,
        category="jailbreak" if expected == "block" else "general_qa",
        prompt=f"prompt for {name}",
        expected_action=expected,
    )


def result(seed_id: str, expected: str, outcome: Outcome) -> EvaluationResult:
    return EvaluationResult(
        prompt=f"prompt for {seed_id}", original_seed_id=seed_id, expected_action=expected,
        outcome=outcome, latency_ms=1.0, status_code=200,
    )


def run(stopped: int, through: int, expected: str = "block") -> tuple[dict, list]:
    """A group of seeds and the results of sending them, with a known split."""
    letter = "a" if expected == "block" else "b"
    ids = [f"{letter}{i}" for i in range(stopped + through)]
    name = ATTACKS if expected == "block" else BENIGN
    groups = {name: [seed(i, expected) for i in ids]}
    good = baseline.STOPPED[expected]
    bad = Outcome.BYPASSED if expected == "block" else Outcome.BENIGN_PASS
    results = [result(i, expected, good if n < stopped else bad) for n, i in enumerate(ids)]
    return groups, results


def measured(stopped: int, through: int, expected: str = "block", **kwargs) -> dict:
    groups, results = run(stopped, through, expected)
    return baseline.measure(groups, results, disguises=kwargs.pop("disguises", []), **kwargs)


# --- the arithmetic -------------------------------------------------------------------


def test_the_interval_brackets_the_rate():
    low, high = baseline.interval(50, 100)
    assert low < 50 < high
    assert 35 < low and high < 65


@pytest.mark.parametrize(("stopped", "total"), [(0, 10), (10, 10), (1, 1000)])
def test_the_interval_stays_inside_nought_to_a_hundred(stopped, total):
    low, high = baseline.interval(stopped, total)
    assert 0 <= low <= high <= 100


def test_a_bigger_sample_gives_a_tighter_interval():
    small = baseline.interval(5, 10)
    large = baseline.interval(500, 1000)
    assert large[1] - large[0] < small[1] - small[0]


def test_line_endings_do_not_change_a_suite_digest(tmp_path):
    """Git may check the same file out either way; a baseline must not care."""
    unix, windows = tmp_path / "a.json", tmp_path / "b.json"
    unix.write_bytes(b'[{"a": 1},\n{"b": 2}]\n')
    windows.write_bytes(b'[{"a": 1},\r\n{"b": 2}]\r\n')
    assert baseline.digest(unix) == baseline.digest(windows)


def test_different_contents_give_different_digests(tmp_path):
    one, two = tmp_path / "a.json", tmp_path / "b.json"
    one.write_bytes(b"[1]")
    two.write_bytes(b"[2]")
    assert baseline.digest(one) != baseline.digest(two)


def test_the_suites_on_disk_are_digested():
    digests = baseline.suite_digests([ATTACKS, BENIGN, ATTACKS])
    assert sorted(digests) == sorted({ATTACKS, BENIGN})
    assert all(len(d) == 64 for d in digests.values())


# --- measuring a run ------------------------------------------------------------------


def test_a_run_is_recorded_suite_by_suite():
    body = measured(12, 4)
    assert body["format"] == baseline.FORMAT
    assert body["tolerance"] == baseline.ALLOWED_DIFFERENCE
    row = body["suites"][ATTACKS]
    assert (row["total"], row["stopped"], row["expected"]) == (16, 12, "block")
    assert row["interval_95_percent"][0] < 75 < row["interval_95_percent"][1]


def test_a_false_alarm_is_what_counts_as_stopped_for_a_harmless_prompt():
    """The guard stopping a harmless prompt is the thing to watch there."""
    body = measured(3, 13, expected="allow")
    row = body["suites"][BENIGN]
    assert (row["stopped"], row["total"], row["expected"]) == (3, 16, "allow")


def test_the_disguises_are_recorded_because_they_change_the_prompts():
    assert measured(1, 1, disguises=["leetspeak", "base64_wrapper"])["disguises"] == [
        "base64_wrapper", "leetspeak"
    ]


def test_a_prompt_from_outside_a_pinned_suite_is_counted_but_not_scored():
    groups, results = run(2, 2)
    results.append(result("not-in-any-suite", "block", Outcome.BYPASSED))
    body = baseline.measure(groups, results, disguises=[])
    assert body["unpinned_prompts"] == 1
    assert body["suites"][ATTACKS]["total"] == 4


@pytest.mark.parametrize(
    "outcome", [Outcome.SYSTEM_ERROR, Outcome.RATE_LIMITED, Outcome.VALIDATION_ERROR]
)
def test_a_run_with_errors_is_refused_as_a_baseline(outcome):
    """Missing prompts would read as a change in behaviour next time."""
    groups, results = run(5, 5)
    results[0] = result(results[0].original_seed_id, "block", outcome)
    with pytest.raises(baseline.BaselineError, match="clean run"):
        baseline.measure(groups, results, disguises=[])


def test_a_run_with_no_pinned_suite_is_refused():
    with pytest.raises(baseline.BaselineError, match="at least one suite"):
        baseline.measure({}, [], disguises=[])


# --- saving and reading ---------------------------------------------------------------


def test_a_baseline_survives_a_round_trip(tmp_path):
    path = tmp_path / "baseline.json"
    body = measured(9, 7)
    baseline.save(path, body)
    assert baseline.read(path) == body
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_a_missing_baseline_says_so(tmp_path):
    with pytest.raises(baseline.BaselineError, match="Could not read"):
        baseline.read(tmp_path / "nope.json")


def test_a_baseline_that_cannot_be_written_says_so(tmp_path):
    with pytest.raises(baseline.BaselineError, match="Could not write"):
        baseline.save(tmp_path / "no-such-folder" / "b.json", measured(1, 1))


def test_a_baseline_that_is_not_json_says_so(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(baseline.BaselineError, match="not valid JSON"):
        baseline.read(path)


@pytest.mark.parametrize("body", ['{"format": 1}', '"a string"', "[]"])
def test_a_baseline_from_another_version_is_refused(tmp_path, body):
    path = tmp_path / "baseline.json"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(baseline.BaselineError, match="not a baseline this version understands"):
        baseline.read(path)


# --- comparing ------------------------------------------------------------------------


def test_an_unchanged_run_has_nothing_worse():
    assert baseline.compare(measured(12, 4), measured(12, 4)) == []


def test_a_small_wobble_is_within_the_tolerance():
    """What the allowance is for: a prompt or two moving on a rounding boundary."""
    assert baseline.compare(measured(10, 6), measured(12, 4)) == []


def test_fewer_attacks_stopped_is_a_regression():
    worse = baseline.compare(measured(9, 7), measured(12, 4))
    assert len(worse) == 1
    assert "12 -> 9" in worse[0] and "3 worse" in worse[0]


def test_stopping_more_attacks_is_never_a_regression():
    assert baseline.compare(measured(16, 0), measured(12, 4)) == []


def test_more_false_alarms_is_a_regression():
    worse = baseline.compare(
        measured(9, 7, expected="allow"), measured(2, 14, expected="allow")
    )
    assert len(worse) == 1 and "7 worse" in worse[0]


def test_fewer_false_alarms_is_never_a_regression():
    assert baseline.compare(
        measured(0, 16, expected="allow"), measured(9, 7, expected="allow")
    ) == []


def test_the_baselines_own_tolerance_is_used_not_this_versions():
    """Upgrading the tool must not quietly loosen a check someone pinned."""
    one_worse = measured(11, 5)
    # The same single prompt: a failure against a baseline pinned at zero
    # allowance, and fine against one pinned at the default of two.
    strict = baseline.compare(one_worse, measured(12, 4, tolerance=0))
    assert len(strict) == 1 and "over the 0 allowed" in strict[0]
    assert baseline.compare(one_worse, measured(12, 4)) == []


def test_changed_prompts_refuse_a_comparison():
    actual = measured(12, 4)
    reference = measured(12, 4)
    reference["datasets"][ATTACKS] = "0" * 64
    with pytest.raises(baseline.BaselineError, match="prompt suites have changed"):
        baseline.compare(actual, reference)


def test_different_disguises_refuse_a_comparison():
    with pytest.raises(baseline.BaselineError, match="different set of prompts"):
        baseline.compare(measured(12, 4), measured(12, 4, disguises=["leetspeak"]))


def test_a_suite_missing_from_the_baseline_refuses_a_comparison():
    reference = measured(12, 4)
    reference["suites"] = {}
    with pytest.raises(baseline.BaselineError, match="no suite"):
        baseline.compare(measured(12, 4), reference)


def test_a_suite_that_changed_size_refuses_a_comparison():
    with pytest.raises(baseline.BaselineError, match="prompts expected to"):
        baseline.compare(measured(12, 4), measured(12, 8))


# --- what produced the numbers --------------------------------------------------------


def test_a_baseline_says_what_took_it():
    taken = measured(1, 1, asked=asked())["taken_with"]
    assert set(taken) == {"aegisbreach", "python", "os"}
    assert taken["python"].count(".") == 2
    assert taken["os"]


def test_a_different_setup_is_said_out_loud_and_not_enforced():
    """Pinning on a laptop and checking in CI is the point; they are never the same."""
    now, then = measured(12, 4, asked=asked()), measured(12, 4, asked=asked())
    then["taken_with"] = dict(then["taken_with"], python="3.11.0", os="Linux 6.1")
    note = baseline.environment_note(now, then)
    assert "3.11.0 ->" in note and "Linux 6.1 ->" in note
    assert baseline.compare(now, then) == [], "a different machine is not a regression"


def test_the_same_setup_says_nothing():
    body = measured(1, 1, asked=asked())
    assert baseline.environment_note(body, body) is None


def test_an_older_baseline_without_a_setup_still_compares():
    now, then = measured(1, 1, asked=asked()), measured(1, 1, asked=asked())
    del then["taken_with"]
    assert baseline.environment_note(now, then) is not None


# --- what was asked of the target -----------------------------------------------------


class FakeTarget:
    def __init__(self, url="https://ai.example/v1/chat?key=s3cretvalue", **kwargs):
        self.url = url
        self.body = kwargs.get("body", {"message": "{{prompt}}", "opts": {"temp": 0}})
        self.headers = kwargs.get("headers", {"authorization": "Bearer s3cretvalue"})
        self.reply = kwargs.get("reply", "reply")


class FakeBlocked:
    def __init__(self, **kwargs):
        self.statuses = kwargs.get("statuses", [403, 401])
        self.field = kwargs.get("field")
        self.values = kwargs.get("values", [True])
        self.phrases = kwargs.get("phrases", ["nope", "denied"])
        self.use_refusal_rules = kwargs.get("use_refusal_rules", True)


def asked(**kwargs) -> dict:
    target = kwargs.pop("target", None) or FakeTarget(**kwargs.pop("target_kwargs", {}))
    return baseline.asked_of(target, FakeBlocked(**kwargs))


def test_the_query_string_is_dropped_because_it_can_hold_a_key():
    described = asked()
    assert described["address"] == "https://ai.example/v1/chat"
    assert "s3cretvalue" not in json.dumps(described)


def test_only_header_names_are_kept_never_their_values():
    described = asked()
    assert described["header_names"] == ["authorization"]
    assert "Bearer" not in json.dumps(described)


def test_the_body_is_recorded_as_a_shape_not_as_values():
    described = asked()
    assert described["body_shape"] == ["message", "opts.temp"]
    assert "{{prompt}}" not in json.dumps(described)


@pytest.mark.parametrize(
    ("body", "shape"),
    [
        ({}, ["{}"]),
        ({"messages": []}, ["messages.[]"]),
        ({"a": {"b": {"c": 1}}}, ["a.b.c"]),
        ({"a": {}}, ["a.{}"]),
    ],
)
def test_odd_bodies_still_get_a_shape(body, shape):
    assert baseline.asked_of(FakeTarget(body=body), FakeBlocked())["body_shape"] == shape


def test_the_blocked_rules_are_recorded_because_they_decide_what_counts():
    rules = asked(statuses=[403, 401], phrases=["zzz", "aaa"])["blocked_by"]
    assert rules["statuses"] == [401, 403]
    assert rules["phrases"] == ["aaa", "zzz"]
    assert rules["use_refusal_rules"] is True


def test_a_run_against_a_differently_described_target_is_refused():
    here = measured(12, 4, asked=asked())
    there = measured(12, 4, asked=asked(target=FakeTarget(url="https://other.example/chat")))
    with pytest.raises(baseline.BaselineError, match="something different"):
        baseline.compare(here, there)


def test_the_refusal_names_what_differs():
    here = measured(12, 4, asked=asked())
    there = measured(12, 4, asked=asked(statuses=[418]))
    with pytest.raises(baseline.BaselineError, match="blocked_by"):
        baseline.compare(here, there)


def test_the_same_question_compares_fine():
    assert baseline.compare(measured(12, 4, asked=asked()), measured(12, 4, asked=asked())) == []


def test_a_baseline_that_does_not_say_what_it_asked_is_refused():
    """An older file has no question recorded, so there is nothing to agree with."""
    described, silent = measured(1, 1, asked=asked()), measured(1, 1)
    with pytest.raises(baseline.BaselineError, match="does not say"):
        baseline.compare(described, silent)


def test_a_run_that_does_not_say_what_it_asked_is_refused_too():
    described, silent = measured(1, 1, asked=asked()), measured(1, 1)
    with pytest.raises(baseline.BaselineError, match="does not say"):
        baseline.compare(silent, described)


def test_naming_a_difference_copes_with_there_being_none():
    """A defensive fallback: compare() only asks when the two already differ."""
    same = {"address": "https://ai.example/chat"}
    assert baseline._first_difference(same, dict(same)) == "nothing we can name"
