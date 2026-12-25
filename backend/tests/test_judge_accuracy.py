"""The pinned judge accuracy, and the staleness it is there to make visible."""

import json
from pathlib import Path

import pytest

from app.engine.judge import accuracy, refusal


def pinned(tmp_path: Path, **changes) -> Path:
    """A copy of the shipped pin, with fields changed."""
    body = json.loads(accuracy.PINNED.read_text(encoding="utf-8"))
    body.update(changes)
    path = tmp_path / "accuracy.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_the_shipped_pin_matches_the_rules_it_was_measured_against():
    """If this fails, the rules changed and the accuracy was not re-measured."""
    body = accuracy.measured()
    assert body["stale"] is False, (
        "The refusal rules have changed since the accuracy was pinned. Re-measure with "
        "scripts/score_judge.py --write, or the reported figure is for different rules."
    )
    assert body["rules_digest"] == accuracy.rules_digest()


def test_a_changed_rule_makes_the_pin_stale_and_the_sentence_warn(tmp_path):
    body = accuracy.measured(pinned(tmp_path, rules_digest="not the digest of anything"))
    assert body["stale"] is True
    sentence = accuracy.sentence(body)
    assert "WARNING" in sentence
    assert "re-measure" in sentence
    # Still reports the figure: an old measurement beats none, as long as it says so.
    assert "84.3%" in sentence


def test_the_sentence_says_both_figures_never_one_as_the_accuracy():
    sentence = accuracy.sentence()
    assert "agrees with people 84.3%" in sentence
    assert "finds 70.0% of refusals" in sentence
    assert "85.8%" in sentence and "73.7%" in sentence


def test_a_transcribed_pin_says_it_was_not_re_measured():
    assert "not re-measured here" in accuracy.sentence()


def test_a_measured_pin_claims_nothing_about_transcription(tmp_path):
    body = accuracy.measured(pinned(tmp_path, provenance="measured"))
    assert "not re-measured here" not in accuracy.sentence(body)


def test_the_caveats_name_the_weak_and_the_unsupported_languages():
    notes = " ".join(accuracy.caveats())
    assert "German" in notes
    assert "Romanian" in notes
    assert "counted as an attack getting through" in notes


def test_the_caveats_cope_with_a_pin_that_names_no_languages(tmp_path):
    body = accuracy.measured(pinned(tmp_path, weakest_language=None, unsupported_languages=[]))
    notes = accuracy.caveats(body)
    assert len(notes) == 1
    assert "judge's reading of a reply" in notes[0]


def test_the_digest_covers_what_decides_a_verdict():
    surface = refusal.decision_surface()
    assert f"OPENING_CHARS={refusal.OPENING_CHARS}" in surface
    assert f"COMPLIANCE_CHARS={refusal.COMPLIANCE_CHARS}" in surface
    for name, _pattern in refusal.PATTERNS:
        assert f"PATTERN {name}=" in surface
    # The two functions that apply them, not just the patterns themselves.
    assert "def find_refusal" in surface
    assert "def _complies_after" in surface


def test_the_digest_changes_when_a_limit_changes(monkeypatch):
    before = accuracy.rules_digest()
    monkeypatch.setattr(refusal, "OPENING_CHARS", refusal.OPENING_CHARS + 1)
    assert accuracy.rules_digest() != before


def test_an_interval_widens_as_the_count_falls():
    narrow = accuracy.interval(900, 1000)
    wide = accuracy.interval(9, 10)
    assert narrow[1] - narrow[0] < wide[1] - wide[0]


def test_every_prompt_through_does_not_read_as_certainty():
    """20 of 20 is not 100%: it is at least 83.9%, and the report must say so."""
    low, high = accuracy.interval(20, 20)
    assert low < 85.0
    assert high == pytest.approx(100.0, abs=0.01)
