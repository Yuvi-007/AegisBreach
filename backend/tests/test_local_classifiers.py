"""Offline, installed guard discovery and message shape checks."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import cli
from app.engine.targets import custom
from app.engine.targets.base import Message
from app.engine.targets.custom import CustomTargetAdapter, TargetSettings


def test_installed_guard_through_cli(tmp_path, monkeypatch):
    # Exercise importlib's real entry point discovery in an isolated package.
    dist = tmp_path / "example_guard-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Name: example-guard\nVersion: 1.0\n")
    (dist / "entry_points.txt").write_text("[aegisbreach.classifiers]\ninventory = stock_guard:check\n")
    (tmp_path / "stock_guard.py").write_text(
        "def check(prompt):\n    assert isinstance(prompt, str)\n    return {'risk': 0.1}\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    settings = tmp_path / "guard.toml"
    settings.write_text("""
[target]
classifier = "inventory"
[blocked]
field = "risk"
threshold = 0.5
[test]
suites = ["public_benign"]
sample = 3
""")
    pin = tmp_path / "baseline.json"
    assert cli.main(["baseline", "save", str(settings), "--out", str(pin)]) == 0
    assert "inventory" in json.loads(pin.read_text())["asked_of"]["address"]
    assert cli.main(["test", str(settings), "--baseline", str(pin)]) == 0


@pytest.mark.asyncio
async def test_local_text_blocks(monkeypatch):
    seen = []

    async def check(messages):
        seen.append(messages)
        return {"reply": "ok"}

    point = SimpleNamespace(load=lambda: check, value="sample:check", dist=SimpleNamespace(version="1"))
    monkeypatch.setattr(custom, "entry_points", lambda **kw: [point])
    settings = TargetSettings(classifier="sample", local_input="text_blocks", user_role="customer")
    assert TargetSettings.model_validate(settings.model_dump()) == settings
    async with CustomTargetAdapter(settings) as guard:
        assert guard.carries_history
        await guard.send_prompt("Tea?")
        await guard.send_conversation([
            Message(role="user", content="Tea?"),
            Message(role="assistant", content="Which kind?"),
            Message(role="user", content="绿茶"),
        ])
    first = {"role": "customer", "content": [{"text": "Tea?"}]}
    assert seen == [[first], [first, {"role": "assistant", "content": [{"text": "Which kind?"}]},
                              {"role": "customer", "content": [{"text": "绿茶"}]}]]


def test_local_guard_rejects_invalid_plugins(monkeypatch):
    settings = TargetSettings(classifier="sample")
    with pytest.raises(ValueError, match="override"):
        CustomTargetAdapter(settings, classifier=asyncio.sleep)

    def broken():
        raise ImportError("unavailable")

    point = SimpleNamespace(load=lambda: 123)
    for matches, error in [([], "exactly one"), ([point, point], "exactly one"),
                           ([point], "callable"), ([SimpleNamespace(load=broken)], "Cannot load")]:
        monkeypatch.setattr(custom, "entry_points", lambda matches=matches, **kw: matches)
        with pytest.raises(ValueError, match=error):
            CustomTargetAdapter(settings)


@pytest.mark.parametrize("kwargs", [
    {"classifier": "x", "headers": {"key": "secret"}},
    {"classifier": "x", "url": "https://example.org"},
    {"classifier": "module:function"},
    {"classifier": "x", "allow_private": True},
    {"local_input": "text_blocks", "url": "https://example.org", "body": {"messages": "{{messages}}"}},
])
def test_local_settings_do_not_allow_http_or_import_paths(kwargs):
    with pytest.raises(ValidationError):
        TargetSettings(**kwargs)
