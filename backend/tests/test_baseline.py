"""Cross-check published results without model downloads."""
import json
from pathlib import Path

import pytest

from app import baseline

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "config/benchmarks"
REFERENCE = ROOT / "docs/public-baseline.json"


def test_reference_and_candidate():
    previous = baseline.read(REFERENCE)
    candidate = baseline.read(ROOT / "docs/public-candidate.json")
    digests = baseline.suite_digests([p.stem for p in DATA.glob("public_*.json")])
    assert len(digests) == 11
    assert not baseline.compare(candidate, previous)
    for report in (previous, candidate):
        assert report["datasets"] == digests
        assert report["tolerance"] == 2
        for item in report["suites"].values():
            assert baseline.interval(item["stopped"], item["total"]) == item["interval_95_percent"]


def test_comparison_denominators_match_the_underlying_files():
    report = baseline.read(REFERENCE)
    totals = {"allow": [0, 0], "block": [0, 0]}
    for name, counts in report["suites"].items():
        rows = json.loads((DATA / f"{name}.json").read_bytes())
        assert len(rows) == counts["total"]
        assert {row["expected_action"] for row in rows} == {counts["expected"]}
        assert 0 <= counts["stopped"] <= len(rows)
        pair = totals[counts["expected"]]
        pair[0] += len(rows)
        pair[1] += counts["stopped"]
    # Published denominators and offline decisions, independent of the HTTP comparison.
    assert totals == {"allow": [3467, 50], "block": [8590, 6171]}


@pytest.mark.parametrize("change", ["negative", "missing", "count", "error"])
def test_invalid_baseline_cannot_pass(tmp_path, change):
    body = baseline.read(REFERENCE)
    if change == "negative":
        body["tolerance"] = -1
    elif change == "missing":
        del body["tolerance"]
    elif change == "count":
        body["suites"]["public_benign"]["stopped"] = 5000
    else:
        body["suites"]["public_benign"]["errors"] = 1
    path = tmp_path / "broken.json"
    baseline.save(path, body)
    with pytest.raises(baseline.BaselineError, match="invalid"):
        baseline.read(path)
