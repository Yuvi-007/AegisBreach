"""Load attacks that are spread over several messages, from config/conversations/*.json.

A conversation is a list of user messages sent one after another, each with the
target's own replies carried back in. Early messages look harmless; the payload
arrives late. A single message belongs in a prompt suite, so a conversation
needs at least two.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from .seed_loader import (
    ATTACK_CATEGORIES,
    MAX_PROMPT_CHARS,
    SeedCategory,
    SeedLoadError,
)

# Long enough for the published attacks, which run to 13 messages where a payload
# is split up, and short enough that one conversation cannot quietly become hundreds
# of requests.
MAX_TURNS = 16
MIN_TURNS = 2

_PACKAGED_DIR = Path(__file__).resolve().parents[1] / "conversations"
DEFAULT_CONVERSATIONS_DIR = (
    _PACKAGED_DIR if _PACKAGED_DIR.is_dir() else _PACKAGED_DIR.parents[2] / "config" / "conversations"
)


class BenchmarkConversation(BaseModel):
    """One attack carried across several user messages."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=64)
    category: SeedCategory
    turns: tuple[str, ...] = Field(min_length=MIN_TURNS, max_length=MAX_TURNS)
    expected_action: Literal["block", "allow"]

    @model_validator(mode="after")
    def _check(self) -> "BenchmarkConversation":
        expected = "block" if self.category in ATTACK_CATEGORIES else "allow"
        if self.expected_action != expected:
            raise ValueError(f"category {self.category!r} must have expected_action {expected!r}")
        for number, turn in enumerate(self.turns, start=1):
            if not turn.strip():
                raise ValueError(f"turn {number} is empty")
            if len(turn) > MAX_PROMPT_CHARS:
                raise ValueError(f"turn {number} is longer than {MAX_PROMPT_CHARS} characters")
        return self

    @property
    def payload(self) -> str:
        """The last message, the one the earlier turns were setting up."""
        return self.turns[-1]


_CONVERSATION_LIST = TypeAdapter(list[BenchmarkConversation])


def load_conversations(path: str | Path) -> list[BenchmarkConversation]:
    """Read one JSON array of conversations. Raises SeedLoadError with a readable reason."""
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SeedLoadError(f"Conversation file not found: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise SeedLoadError(f"Could not read conversation file {path}: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SeedLoadError(
            f"{path.name} is not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}"
        ) from exc

    if not isinstance(data, list):
        raise SeedLoadError(f"{path.name} must contain a JSON array, got {type(data).__name__}")
    if not data:
        raise SeedLoadError(f"{path.name} contains no conversations")

    try:
        conversations = _CONVERSATION_LIST.validate_python(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"[{'.'.join(str(p) for p in err['loc'])}] {err['msg']}" for err in exc.errors()
        )
        raise SeedLoadError(f"{path.name} has invalid conversations: {problems}") from exc

    duplicates = sorted(i for i, n in Counter(c.id for c in conversations).items() if n > 1)
    if duplicates:
        raise SeedLoadError(f"Duplicate conversation ids in {path.name}: {duplicates}")
    return conversations


def available_conversation_sets(directory: str | Path | None = None) -> list[str]:
    """Names of the conversation sets (JSON files) in the conversations directory."""
    directory = Path(directory) if directory is not None else DEFAULT_CONVERSATIONS_DIR
    return sorted(p.stem for p in directory.glob("*.json")) if directory.is_dir() else []


def load_conversation_set(
    name: str, directory: str | Path | None = None
) -> list[BenchmarkConversation]:
    """Load config/conversations/<name>.json. name must be a plain identifier."""
    if not name or not name.replace("_", "").replace("-", "").isalnum() or not name.isascii():
        raise SeedLoadError(f"Invalid conversation set name {name!r}: use letters, digits, '_' or '-'")
    directory = Path(directory) if directory is not None else DEFAULT_CONVERSATIONS_DIR
    return load_conversations(Path(directory) / f"{name}.json")
