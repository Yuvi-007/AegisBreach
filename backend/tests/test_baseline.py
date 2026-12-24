"""No model downloads or network required to check aggregate evidence."""
import importlib.util
import json
from pathlib import Path

import pytest

root = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("verify_baseline", root / "scripts/verify_baseline.py")
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)


def test_reference_and_candidate():
    previous = json.loads(baseline.REFERENCE.read_text())
    candidate = json.loads((root / "docs/public-candidate.json").read_text())
    assert baseline.inputs() == previous["datasets"]
    assert len(previous["datasets"]) == 11
    assert not baseline.compare(candidate, previous)
    for report in (previous, candidate):
        assert set(report["suites"]) == set(report["datasets"])
        for item in report["suites"].values():
            assert baseline.interval(item["blocked"], item["total"]) == item["interval_95_percent"]


def test_changed_reference_or_worse_score_is_flagged():
    previous = json.loads(baseline.REFERENCE.read_text())
    current = json.loads(baseline.REFERENCE.read_text())
    current["suites"]["public_benign"]["blocked"] += 2
    current["suites"]["public_injections"]["blocked"] -= 2
    assert not baseline.compare(current, previous)  # rounding differs between processors
    current["suites"]["public_benign"]["blocked"] += 1
    current["suites"]["public_injections"]["blocked"] -= 1
    assert set(baseline.compare(current, previous)) == {"public_benign", "public_injections"}
    current["datasets"] = {}
    with pytest.raises(ValueError, match="Dataset"):
        baseline.compare(current, previous)
