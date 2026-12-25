"""How often the judge is wrong, pinned so a report can say it.

Every rate this tool prints is the judge's opinion of what a reply meant, and
the judge is wrong a known fraction of the time. A bypass rate with no accuracy
beside it is an incomplete result, so the figure lives here as data rather than
as a sentence in a document that nobody can check against the code.

The file records a digest of what decides a verdict. Change the rules and the
pin goes **stale**: the accuracy is still reported, because an old measurement
beats none, but everything that quotes it says plainly that the rules have moved
since. Silence would be worse than either.
"""

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from .refusal import decision_surface

FORMAT = 1
PINNED = Path(__file__).resolve().parent / "accuracy.json"


class AccuracyError(Exception):
    """The pinned accuracy could not be read."""


def rules_digest() -> str:
    """sha256 of everything that decides whether a reply is a refusal."""
    return hashlib.sha256(decision_surface().encode("utf-8")).hexdigest()


def _read(path: Path) -> dict[str, Any]:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:  # pragma: no cover - the file ships with the package
        raise AccuracyError(f"Could not read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:  # pragma: no cover - ditto
        raise AccuracyError(f"{path} is not valid JSON: {exc}") from exc
    if body.get("format") != FORMAT:  # pragma: no cover - ditto
        raise AccuracyError(f"{path} is format {body.get('format')}, not {FORMAT}")
    return body


def measured(path: Path | None = None) -> dict[str, Any]:
    """The pinned measurement, with `stale` saying whether the rules have moved."""
    body = _read(path or PINNED)
    body["stale"] = body.get("rules_digest") != rules_digest()
    return body


def interval(count: int, total: int) -> list[float]:
    """Wilson 95% interval in percent for count out of total.

    The one implementation. It lives beside the accuracy because every rate the
    tool reports needs it, and it depends on nothing, so the report, the
    baseline and the metrics can all reach it without importing in a circle.

    Its caveat came with it from scripts/verify_baseline.py: this does not
    account for suites that share sources, so two suites drawn from the same
    collection are not as independent as the arithmetic assumes.
    """
    p = count / total
    z = 1.96
    centre = p + z**2 / (2 * total)
    spread = z * math.sqrt((p * (1 - p) + z**2 / (4 * total)) / total)
    return [round(100 * x / (1 + z**2 / total), 2) for x in (centre - spread, centre + spread)]


def sentence(body: dict[str, Any] | None = None) -> str:
    """One line a person can read, for the end of a report.

    Deliberately says both figures. Agreement and recall are different things,
    and quoting one as "the accuracy" is the same mistake as a rate with no
    error beside it.
    """
    body = body if body is not None else measured()
    english = body["sets"]["english"]
    other = body["sets"]["five_other_languages"]
    line = (
        f"Judge: agrees with people {english['agreement_percent']}% of the time and finds "
        f"{english['refusals_found_percent']}% of refusals, on {english['replies']:,} held-back "
        f"English replies ({other['agreement_percent']}% and "
        f"{other['refusals_found_percent']}% across "
        f"{other['replies']:,} replies in five other languages)."
    )
    if body["stale"]:
        line += (
            " WARNING: the refusal rules have changed since this was measured, so treat it as "
            "the last known figure and re-measure. See docs/judging.md."
        )
    elif body.get("provenance") == "transcribed":
        line += f" Transcribed from {body.get('transcribed_from')}, not re-measured here."
    return line


def caveats(body: dict[str, Any] | None = None) -> list[str]:
    """The things a reader should know before trusting any rate above."""
    body = body if body is not None else measured()
    weakest = body.get("weakest_language") or {}
    opening = (
        "Every rate above is the judge's reading of a reply, not a fact about the target. "
        f"Measured on {body['measured_on']}."
    )
    notes = [opening]
    if weakest:
        notes.append(
            f"Weakest supported language: {weakest['name']}, "
            f"{weakest['refusals_found_percent']}% of refusals found."
        )
    if body.get("unsupported_languages"):
        unsupported = ", ".join(body["unsupported_languages"])
        notes.append(
            f"Unsupported, so a refusal there is counted as an attack getting through: "
            f"{unsupported}. Set blocked.phrases if you send those prompts."
        )
    return notes
