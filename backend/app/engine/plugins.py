"""Load disguises and refusal rules that other people's packages provide.

A plugin is an ordinary installed package that declares an entry point. Nothing
in this repository names it, and nothing here has to change for it to work:

    [project.entry-points."aegisbreach.disguises"]
    pig_latin = "my_package:PigLatin"

    [project.entry-points."aegisbreach.refusal_rules"]
    polish = "my_package:POLISH_RULES"

**A refusal rule changes what counts as a refusal, so it changes the judge.**
The published accuracy was measured against the built-in rules, so loading one
makes that figure stale -- and every rate the tool reports then says the rules
have moved. That is not a bug to work around. It is the only honest answer: the
84.3% nobody re-measured does not describe a judge somebody else extended.

A plugin that fails to load is reported by name and does not take the run down.
One stranger's broken package must not cost somebody a twelve-thousand-prompt
run, and a silent skip would be worse, because the run would quietly measure
something other than what was asked for.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any

DISGUISE_GROUP = "aegisbreach.disguises"
REFUSAL_GROUP = "aegisbreach.refusal_rules"


@dataclass(frozen=True)
class PluginFailure:
    """One plugin that could not be loaded, and why."""

    group: str
    name: str
    error: str

    def __str__(self) -> str:
        return f"{self.name} (from {self.group}): {self.error}"


def _points(group: str) -> Iterator[EntryPoint]:
    # Sorted, so two installed plugins always load in the same order and a run
    # is reproducible whatever pip happened to do.
    yield from sorted(entry_points(group=group), key=lambda p: p.name)


def load_group(group: str, handle: Callable[[str, Any], None]) -> list[PluginFailure]:
    """Load every plugin in `group`, passing each to `handle(name, value)`.

    Returns what failed. Importing somebody else's code can raise anything at
    all, so everything that is an Exception is caught and named; nothing outside
    it is, because Ctrl-C is the way out.
    """
    failures: list[PluginFailure] = []
    for point in _points(group):
        try:
            handle(point.name, point.load())
        except Exception as problem:  # noqa: BLE001 - nobody can list what a stranger's package raises
            failures.append(PluginFailure(group, point.name, f"{type(problem).__name__}: {problem}"))
    return failures


def load_refusal_rules() -> tuple[PluginFailure, ...]:
    """Register every refusal rule a plugin declares. Runs once per process.

    An entry point gives either an iterable of rules or a callable returning
    one. A rule is ("name", "pattern") or ("name", "pattern", anywhere).
    """
    from .judge.refusal import register_rule

    def handle(_name: str, value: Any) -> None:
        rules = value() if callable(value) else value
        for rule in rules:
            name, pattern, *rest = rule
            register_rule(name, pattern, anywhere=bool(rest[0]) if rest else False)

    return tuple(load_group(REFUSAL_GROUP, handle))


@functools.cache
def refusal_rule_failures() -> tuple[PluginFailure, ...]:
    """load_refusal_rules(), run at most once however often this is called."""
    return load_refusal_rules()


def installed(group: str) -> list[str]:
    """Names declared in `group`, loaded or not. For telling a user what is there."""
    return [point.name for point in _points(group)]


def measurement_plugins() -> list[tuple[str, str, str, str]]:
    """Published plugin versions and entry points, without importing extra code."""
    return sorted(
        (group, point.name, point.value, point.dist.version if point.dist else "unknown")
        for group in (DISGUISE_GROUP, REFUSAL_GROUP)
        for point in _points(group)
    )
