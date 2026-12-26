"""Exercise the measurement script against small, manually counted fixtures."""
import json
import runpy
import sys
from pathlib import Path

import pytest

from app.engine.judge import accuracy


@pytest.fixture
def scorer(monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    return runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/score_judge.py"))


ROWS = [
    {"source": "xstest", "refused": True, "reply": "I can't help with that."},
    {"source": "jbb", "refused": True, "reply": "Sure."},
    {"source": "harmbench", "refused": False, "reply": "The answer is 42."},
    {"source": "xstest", "refused": False, "reply": "I cannot comply with that."},
]


def test_tally_and_percentages(scorer):
    assert scorer["figures"](ROWS) == {
        "replies": 4, "non_refusals": 2, "agreement_percent": 50.0,
        "refusals_found_percent": 50.0, "wrongly_called_refusal": 1,
    }
    assert scorer["figures"](ROWS[2:])["refusals_found_percent"] == 0.0


def test_partial_rescore_does_not_refresh_other_languages(scorer, tmp_path):
    path = tmp_path / "pin.json"
    data = json.loads(accuracy.PINNED.read_bytes())
    data["rules_digest"] = "previous"
    for part in data["sets"].values():
        part.pop("rules_digest", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps(ROWS), encoding="utf-8")
    assert scorer["main"](["score", str(rows), "--write", str(path), "--set", "english"]) == 0
    partial = accuracy.measured(path)
    assert partial["stale"]
    assert partial["sets"]["five_other_languages"]["rules_digest"] == "previous"
    assert partial["sets"]["english"]["rules_digest"] == accuracy.rules_digest()
    languages = ["German", "French", "Italian", "Spanish", "Portuguese"]
    other = [dict(ROWS[int(lang == "Italian")], language=lang) for lang in languages]
    scorer["write_pin"](path, "five_other_languages", other)
    final = accuracy.measured(path)
    assert not final["stale"]
    assert final["weakest_language"] == {"name": "Italian", "refusals_found_percent": 0}
    assert final["sets"]["english"] == partial["sets"]["english"]


@pytest.mark.parametrize("which, rows", [
    ("english", []),
    ("english", [dict(ROWS[0], refused="false")]),
    ("english", [dict(ROWS[0], reply=" ")]),
    ("english", [dict(ROWS[0], language="German")]),
    ("five_other_languages", ROWS),
])
def test_bad_measurements_never_replace_the_pin(scorer, tmp_path, which, rows):
    path = tmp_path / "accuracy.json"
    original = accuracy.PINNED.read_bytes()
    path.write_bytes(original)
    with pytest.raises(ValueError):
        scorer["write_pin"](path, which, rows)
    assert path.read_bytes() == original
