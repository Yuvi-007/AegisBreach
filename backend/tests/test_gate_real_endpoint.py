"""Offline tests for scripts/gate_real_endpoint.py.

The gate decides whether a run against a real, throttling endpoint lost
anything. Nothing here touches a network: every test drives `check()` with a
report built by hand, because the failures that matter -- a missing result, a
duplicated one, a reordered one, one that was never scored -- are exactly the
ones a passing live run will never show you.

Four of these pin defects that the first version of the script really had. They
are written against the behaviour, not against today's source, so they would
fail again if the behaviour came back.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_script():
    """Import the script by path. It is not a package, and not part of the app."""
    spec = importlib.util.spec_from_file_location(
        "gate_real_endpoint", ROOT / "scripts" / "gate_real_endpoint.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gate = load_script()


def report(ids, *, outcomes=None, retries=1, causes=None):
    """A report shaped like the real one, carrying only what check() reads."""
    outcomes = outcomes or {}
    if causes is None and retries:
        causes = {"throttled": retries}
    results = [
        {"original_seed_id": seed, "outcome": outcomes.get(seed, "BENIGN_PASS")}
        for seed in ids
    ]
    counts: dict[str, int] = {}
    for result in results:
        counts[result["outcome"]] = counts.get(result["outcome"], 0) + 1
    return {
        "results": results,
        "metrics": {
            "retries": retries,
            "retries_by_cause": causes or {},
            "outcome_counts": counts,
        },
    }


ASKED = ["a", "b", "c", "d"]


def test_a_clean_run_passes():
    assert gate.check(report(ASKED), ASKED, 0) == []


def test_a_missing_result_fails():
    problems = gate.check(report(["a", "b", "c"]), ASKED, 0)
    assert any("missing" in p for p in problems), problems
    assert any("first: d" in p for p in problems), problems


def test_a_duplicated_result_fails():
    problems = gate.check(report(["a", "b", "b", "c"]), ASKED, 0)
    assert any("duplicated" in p for p in problems), problems


def test_a_reordered_result_fails():
    """The first version compared the ids against their own ordering, which is
    true of every list, so a reordered run passed. The report is written in
    input order, and an out-of-order one means results were matched wrongly."""
    problems = gate.check(report(["b", "a", "c", "d"]), ASKED, 0)
    assert problems, "a reordered run must not pass"
    assert any("wrong order" in p for p in problems), problems


def test_a_substituted_result_fails():
    """Same count, same order, one id that was never asked for."""
    problems = gate.check(report(["a", "b", "x", "d"]), ASKED, 0)
    assert any("not asked for" in p for p in problems), problems
    assert any("first: x" in p for p in problems), problems


@pytest.mark.parametrize("outcome", ["RATE_LIMITED", "SYSTEM_ERROR", "VALIDATION_ERROR"])
def test_an_unscored_result_fails(outcome):
    """RATE_LIMITED is the one that matters most and the one the first version
    left out: a prompt that ran out of retries and stayed throttled is the lost
    result this whole gate exists to catch."""
    problems = gate.check(report(ASKED, outcomes={"c": outcome}), ASKED, 0)
    assert any(outcome in p and "unscored" in p for p in problems), problems


def test_every_error_outcome_the_product_counts_is_checked():
    """Pinned against the product's own set, so a new error outcome cannot be
    added there and silently go unchecked here."""
    from app.engine.judge.evaluator import ERROR_OUTCOMES

    assert gate.UNSCORED == {outcome.value for outcome in ERROR_OUTCOMES}


def test_a_run_with_no_retries_fails():
    """No retry means the throttle was never met, so the run proves delivery
    only -- which is what the 26 December attempt already proved."""
    problems = gate.check(report(ASKED, retries=0), ASKED, 0)
    assert any("no retries" in p for p in problems), problems


def test_a_run_retried_only_by_faults_is_not_a_throttled_run():
    """Issue #60. Any retry used to count, and the gate had to call the causal
    link inconclusive. A 5xx or a dropped connection is a flaky endpoint, which
    is a different claim from a throttled one."""
    problems = gate.check(
        report(ASKED, retries=4, causes={"server_error": 3, "dropped": 1}), ASKED, 0
    )
    assert any("none of them was a 429" in p for p in problems), problems
    assert any("flaky endpoint rather than a throttled one" in p for p in problems), problems


def test_a_run_retried_by_a_throttle_among_others_passes():
    """One 429 is the evidence; the other causes are allowed to be there too."""
    assert gate.check(
        report(ASKED, retries=5, causes={"throttled": 1, "server_error": 3, "dropped": 1}),
        ASKED,
        0,
    ) == []


def test_a_report_with_no_causes_recorded_fails_rather_than_passing_quietly():
    """An older report, or one from a tool before issue #60. Absent evidence is
    not evidence, so the gate refuses it instead of assuming the best."""
    problems = gate.check(report(ASKED, retries=2, causes={}), ASKED, 0)
    assert any("no causes recorded" in p for p in problems), problems


def test_a_failed_run_fails_the_gate():
    """The tool's own exit code counts. A gate that prints "exit 1" and then
    PASSED is the CI log that ends in PASSED while the job goes red."""
    problems = gate.check(report(ASKED), ASKED, 1)
    assert any("exited 1" in p for p in problems), problems


def test_the_expected_ids_come_from_the_products_own_sampler():
    """Not from the answer's own shape. Same name and size, same ids, in file
    order -- which is the only reason an order check can mean anything."""
    from app.engine.seed_loader import load_suite, sample_seeds

    picked = gate.expected_ids(12)
    assert picked == [s.id for s in sample_seeds(load_suite(gate.SUITE), 12, gate.SUITE)]
    assert len(picked) == 12
    assert len(set(picked)) == 12
    assert gate.expected_ids(12) == picked, "the sampler must be deterministic"


def test_the_probe_uses_the_safe_client_unless_private_is_allowed():
    """The adapter refuses private and internal addresses unless asked; a probe
    on a plain client would reach an address the tool itself will not."""
    source = (ROOT / "scripts" / "gate_real_endpoint.py").read_text(encoding="utf-8")
    assert "create_safe_client" in source
    assert 'build = httpx.AsyncClient if target.get("allow_private") else create_safe_client' in source
