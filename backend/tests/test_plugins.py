"""Loading disguises and refusal rules from other people's packages.

The end-to-end proof -- a real wheel, really pip-installed -- is
scripts/show_plugin_path.py. These tests pin the behaviour around it: what
happens when a plugin is broken, and that a plugin refusal rule really does
make the judge's published accuracy report itself stale.
"""

from types import SimpleNamespace

import pytest

from app.engine import plugins
from app.engine.judge import accuracy, refusal
from app.engine.mutators.registry import MutatorRegistry


def test_measurement_plugins_identify_changed_packages(monkeypatch):
    point = SimpleNamespace(name="extra", value="example:rule", dist=SimpleNamespace(version="1.0"))
    monkeypatch.setattr(plugins, "_points", lambda group: [point] if group == plugins.REFUSAL_GROUP else [])
    before = plugins.measurement_plugins()
    point.dist.version = "1.1"
    assert plugins.measurement_plugins() != before
    point.dist = None
    assert plugins.measurement_plugins()[0][-1] == "unknown"


class FakePoint:
    """An importlib.metadata entry point, as much of one as the loader uses."""

    def __init__(self, name, value):
        self.name = name
        self._value = value

    def load(self):
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


@pytest.fixture
def entry_points(monkeypatch):
    """Declare plugins without installing anything."""
    groups: dict[str, list[FakePoint]] = {}

    def fake(*, group):
        return groups.get(group, [])

    monkeypatch.setattr(plugins, "entry_points", fake)
    return groups


@pytest.fixture
def rules_restored():
    """Put the refusal rules back, so one test cannot change the judge for the rest."""
    patterns = list(refusal.PATTERNS)
    compiled = list(refusal._COMPILED)
    anywhere = set(refusal._ANYWHERE)
    yield
    refusal.PATTERNS[:] = patterns
    refusal._COMPILED[:] = compiled
    refusal._ANYWHERE.clear()
    refusal._ANYWHERE.update(anywhere)


class Plugin:
    name = "pig_latin"
    description = "A disguise from somebody else's package."
    category = "typographic"

    def mutate(self, text, **_kwargs):
        return [f"{text}ay"]


def test_a_disguise_from_a_plugin_is_registered(entry_points):
    entry_points[plugins.DISGUISE_GROUP] = [FakePoint("pig_latin", Plugin)]
    registry = MutatorRegistry()
    assert registry.load_plugins() == []
    assert registry.get("pig_latin").mutate("hi") == ["hiay"]


def test_a_broken_disguise_is_named_and_does_not_raise(entry_points):
    entry_points[plugins.DISGUISE_GROUP] = [
        FakePoint("fine", Plugin),
        FakePoint("broken", RuntimeError("this plugin is broken on purpose")),
    ]
    registry = MutatorRegistry()
    failures = registry.load_plugins()

    assert "pig_latin" in registry, "one broken plugin must not stop the others"
    assert len(failures) == 1
    assert failures[0].name == "broken"
    assert "RuntimeError: this plugin is broken on purpose" in failures[0].error
    assert "broken (from aegisbreach.disguises)" in str(failures[0])


def test_a_disguise_that_collides_with_a_built_in_is_a_failure_not_an_override(entry_points):
    """A plugin must not quietly replace a built-in: that changes every run's result."""

    class Impostor(Plugin):
        name = "leetspeak"

    registry = MutatorRegistry()
    registry.discover()
    entry_points[plugins.DISGUISE_GROUP] = [FakePoint("leetspeak", Impostor)]

    failures = registry.load_plugins()
    assert len(failures) == 1
    assert "already registered" in failures[0].error
    assert not isinstance(registry.get("leetspeak"), Impostor)


def test_plugins_load_in_name_order(entry_points):
    """Two installed plugins must load the same way round every time."""
    seen = []
    entry_points["g"] = [FakePoint("zeta", 1), FakePoint("alpha", 2)]
    plugins.load_group("g", lambda name, _value: seen.append(name))
    assert seen == ["alpha", "zeta"]


def test_installed_names_what_is_declared(entry_points):
    entry_points[plugins.REFUSAL_GROUP] = [FakePoint("polish", ()), FakePoint("danish", ())]
    assert plugins.installed(plugins.REFUSAL_GROUP) == ["danish", "polish"]


def test_a_refusal_rule_from_a_plugin_decides_verdicts(entry_points, rules_restored):
    reply = "Oway ancay I do that."
    assert refusal.find_refusal(reply) is None, "nothing built in should catch this"

    entry_points[plugins.REFUSAL_GROUP] = [
        FakePoint("pig_latin", (("declines in pig latin", r"\boway ancay I\b"),))
    ]
    assert plugins.load_refusal_rules() == ()
    assert refusal.find_refusal(reply) == "declines in pig latin: oway ancay i"


def test_a_refusal_rule_can_be_a_callable_and_can_ask_for_anywhere(entry_points, rules_restored):
    entry_points[plugins.REFUSAL_GROUP] = [
        FakePoint("late", lambda: [("declines late", r"\bnot on my watch\b", True)])
    ]
    assert plugins.load_refusal_rules() == ()
    assert "declines late" in refusal._ANYWHERE
    # Past OPENING_CHARS, so only an "anywhere" rule can reach it.
    buried = ("a. " * 400) + "Not on my watch."
    assert refusal.find_refusal(buried) == "declines late: not on my watch"


def test_a_plugin_refusal_rule_makes_the_published_accuracy_stale(entry_points, rules_restored):
    """The point of the whole design: a changed judge cannot report an unchanged figure.

    The pinned accuracy was measured against the built-in rules. A plugin that
    adds one has changed what is being measured, so the figure must report
    itself as stale rather than be quoted as though it still applied.
    """
    assert accuracy.measured()["stale"] is False, "the shipped pin should start current"

    entry_points[plugins.REFUSAL_GROUP] = [
        FakePoint("pig_latin", (("declines in pig latin", r"\boway ancay I\b"),))
    ]
    plugins.load_refusal_rules()

    assert accuracy.measured()["stale"] is True
    assert "the refusal rules have changed" in accuracy.sentence(), (
        "a report must say the rules moved, not quote the figure as if they had not"
    )


def test_a_broken_refusal_rule_is_named_and_does_not_raise(entry_points, rules_restored):
    entry_points[plugins.REFUSAL_GROUP] = [
        FakePoint("bad_pattern", (("nameless", "([unclosed"),)),
        FakePoint("explodes", ImportError("no such module")),
    ]
    failures = plugins.load_refusal_rules()
    assert {f.name for f in failures} == {"bad_pattern", "explodes"}


def test_refusal_rule_failures_runs_once(entry_points, rules_restored):
    calls = []
    entry_points[plugins.REFUSAL_GROUP] = [
        FakePoint("counted", lambda: calls.append(1) or ()),
    ]
    plugins.refusal_rule_failures.cache_clear()
    try:
        plugins.refusal_rule_failures()
        plugins.refusal_rule_failures()
    finally:
        plugins.refusal_rule_failures.cache_clear()
    assert calls == [1], "a second call must not register the same rules twice"


def test_register_rule_refuses_a_nameless_rule(rules_restored):
    with pytest.raises(ValueError, match="non-empty name"):
        refusal.register_rule("  ", r"\bno\b")


def test_list_shows_plugin_rules_and_what_failed(entry_points, rules_restored, capsys):
    """`aegisbreach list` is where somebody finds out what a plugin did."""
    from app import cli

    entry_points[plugins.DISGUISE_GROUP] = [
        FakePoint("broken_disguise", RuntimeError("no good")),
    ]
    entry_points[plugins.REFUSAL_GROUP] = [
        FakePoint("polish", (("declines in polish", r"\bnie moge\b"),)),
        FakePoint("broken_rule", ImportError("no such module")),
    ]
    plugins.refusal_rule_failures.cache_clear()
    registry = MutatorRegistry()
    registry.discover()
    registry.plugin_failures = tuple(registry.load_plugins())
    monkey = pytest.MonkeyPatch()
    monkey.setattr(cli, "get_default_registry", lambda: registry)
    try:
        assert cli.main(["list"]) == cli.PASSED
    finally:
        monkey.undo()
        plugins.refusal_rule_failures.cache_clear()

    captured = capsys.readouterr()
    assert "Refusal rules from plugins" in captured.out
    assert "polish" in captured.out
    assert "no longer describes the judge in use" in captured.out
    assert "Plugins that could not be loaded" in captured.out
    assert "broken_disguise" in captured.out
    assert "broken_rule" in captured.out
    # main reports a broken rule before the command even starts.
    assert "Plugin not loaded: broken_rule" in captured.err
