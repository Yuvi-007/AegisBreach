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


def test_a_transcribed_pin_says_it_was_not_re_measured(tmp_path):
    """Built here, not read from the shipped pin.

    This used to assert on the shipped file, so it passed only while that file
    happened to be transcribed, and failed the moment the judge was actually
    re-measured — a test of what shipped rather than of what the code does.
    """
    body = accuracy.measured(pinned(tmp_path, provenance="transcribed"))
    assert "not re-measured here" in accuracy.sentence(body)


def test_the_shipped_pin_was_measured_and_not_transcribed():
    """Every set ships as a measurement, so no reported figure is a retyped one.

    It was transcribed from docs/judging.md for two days, which was honest but
    is not the same as a number this tool produced. Re-measured on 26 December
    2026 against all four collections; every figure came back identical, which
    is evidence the transcription was faithful, not evidence it was unnecessary.
    """
    body = json.loads(accuracy.PINNED.read_text(encoding="utf-8"))
    assert body["provenance"] == "measured"
    transcribed = [n for n, s in body["sets"].items() if s.get("provenance") != "measured"]
    assert not transcribed, f"still transcribed: {transcribed}"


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


# --- Which verdicts the judge's error actually covers -------------------------------------
#
# Found by pointing the tool at a third-party guard that answers 403: every verdict
# came from the status rule, and the report still called them "the judge's reading
# of a reply". That was false, and it overstated the uncertainty of a verdict the
# target had made itself.


def test_nothing_known_means_the_old_wording():
    """With no counts, say the plain thing rather than invent a split."""
    assert "judge's reading of a reply" in accuracy.caveats()[0]
    assert "judge's reading of a reply" in accuracy.caveats(by_rule={})[0]


def test_a_target_that_states_its_own_verdict_is_not_the_judge_reading():
    notes = accuracy.caveats(by_rule={"status": 200, "target": 25})
    assert "read none of these replies" in notes[0]
    assert "judge's reading of a reply" not in notes[0]


def test_a_run_the_judge_decided_entirely_keeps_the_plain_wording():
    notes = accuracy.caveats(by_rule={"judge": 225})
    assert "Every rate above is the judge's reading of a reply" in notes[0]


def test_a_mixed_run_says_how_much_the_error_covers():
    """A guard answering 403 for blocks, with the judge reading what it allows."""
    notes = accuracy.caveats(by_rule={"status": 161, "judge": 64})
    assert "decided 64 of these 225 verdicts" in notes[0]
    assert "the other 161" in notes[0]


def test_covers_counts_only_what_the_judge_decided():
    assert accuracy.covers(None) == (0, 0)
    assert accuracy.covers({}) == (0, 0)
    assert accuracy.covers({"judge": 10}) == (10, 10)
    assert accuracy.covers({"status": 10}) == (0, 10)
    assert accuracy.covers({"status": 6, "field": 2, "target": 1, "judge": 3}) == (3, 12)


def test_a_phrase_from_the_settings_is_not_the_judge_either():
    """`phrase` is the user's own wording, matched without the refusal rules."""
    judged, total = accuracy.covers({"phrase": 5, "judge": 5})
    assert (judged, total) == (5, 10)
