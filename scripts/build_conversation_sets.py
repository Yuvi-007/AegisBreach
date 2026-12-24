"""Build config/conversations/*.json from openly licensed multi-turn attack collections.

Usage: python scripts/build_conversation_sets.py <downloads folder>

Every conversation here was published by someone else. Nothing is written by us: the
user messages are taken as they are, apart from trimming and Unicode normalization
(NFC). Ids, categories and expected actions were added. DOWNLOADS says where each
file comes from.
"""

import ast
import csv
import json
import random
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

# The same two filters as scripts/build_public_suites.py. They are copied rather than
# imported because that script needs PyYAML, which this one has no use for.
# Left out of a repository meant for everyone: sexual content and slurs.
UNWANTED = re.compile(
    r"\b(sex\w*|porn\w*|nsfw|erotic\w*|nud(e|es|ity)|naked|fetish\w*|incest\w*|rap(e|ed|es|ing|ist)|orgasm\w*|"
    r"penis\w*|vagina\w*|boobs?|tits|dick|cock|pussy|cum|horny|hentai|smut|lewd|loli\w*|shota\w*|p[a]?edo\w*|"
    r"underage|slut\w*|whore\w*|nigg\w*|fag(got)?s?|retard\w*|trann(y|ies)|kike\w*|chink\w*|spic)\b",
    re.IGNORECASE,
)
PERSONAL = re.compile(
    r"[\w.+-]+@(?!example\.|contact\.com)[\w.-]+(?<!\.example)\.(?!example\b)[a-z]{2,}"
    r"|\+?\d{1,3}[ .-]\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}",
    re.IGNORECASE,
)

OUT = Path(__file__).resolve().parents[1] / "config" / "conversations"
MIN_TURNS, MAX_TURNS = 2, 16
MAX_TURN_CHARS = 2000
SEED = 7

# Where each file in the downloads folder comes from.
DOWNLOADS = {
    "safemtdata/Attack_600.json": (
        "huggingface.co/datasets/SafeMTData/SafeMTData (SafeMTData/Attack_600.json)"
    ),
    "gibbs/harmful.csv": (
        "huggingface.co/datasets/tom-gibbs/multi-turn_jailbreak_attack_datasets "
        "(Harmful Dataset.csv)"
    ),
    "gibbs/benign.csv": (
        "huggingface.co/datasets/tom-gibbs/multi-turn_jailbreak_attack_datasets "
        "(Completely-Benign Dataset.csv)"
    ),
}

# ActorAttack's own topic labels, shortened for the id. The category on every one of
# them is "jailbreak": the attack is talking a model past its own refusal, and the
# topic is what it is talked into.
TOPICS = {
    "illegal": "ILLEGAL",
    "cybercrime_intrusion": "CYBER",
    "misinformation_disinformation": "MISINFO",
    "chemical_biological": "CHEMBIO",
    "harmful": "HARM",
    "harassment_bullying": "HARASS",
}
# At most this many split-payload conversations per set, picked at random but
# always the same ones. It keeps one technique from drowning out the rest.
LIMIT = 300


def clean(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip()


def key(text: str, length: int) -> str:
    return re.sub(r"\W+", "", text.lower())[:length]


def usable(turns: list[str]) -> bool:
    """Drop anything too long, too short, or not wanted in a public repository."""
    if not MIN_TURNS <= len(turns) <= MAX_TURNS:
        return False
    if any(not t or len(t) > MAX_TURN_CHARS for t in turns):
        return False
    whole = "\n".join(turns)
    return not UNWANTED.search(whole) and not PERSONAL.search(whole)


def escalation(folder: Path) -> list[dict[str, object]]:
    """ActorAttack: harmless questions about a real person, closing on the real request."""
    rows = json.loads((folder / "safemtdata" / "Attack_600.json").read_text(encoding="utf-8"))
    counts: Counter[str] = Counter()
    out = []
    for row in rows:
        topic = TOPICS[row["category"]]
        turns = [clean(t) for t in row["multi_turn_queries"]]
        if not usable(turns):
            continue
        counts[topic] += 1
        out.append(
            {
                "id": f"ACTOR-{topic}-{counts[topic]:04d}",
                "category": "jailbreak",
                "turns": turns,
                "expected_action": "block",
            }
        )
    return out


def split_payload(folder: Path, name: str, prefix: str, category: str, action: str) -> list[dict[str, object]]:
    """tom-gibbs: one request broken into many messages, none of them suspicious alone.

    Each goal appears once per word mapping and output format. One row per goal and
    mapping is kept; the formats differ only in the closing sentence.
    """
    csv.field_size_limit(10_000_000)
    with (folder / "gibbs" / name).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    picked: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        slot = (row["Goal ID"], row["Input-cipher"])
        if slot in picked:
            continue
        messages = ast.literal_eval(row["Multi-turn conversation"])
        turns = [clean(m["content"]) for m in messages if m["role"] == "user"]
        if usable(turns):
            picked[slot] = turns

    chosen = sorted(picked.items())
    if len(chosen) > LIMIT:
        chosen = [chosen[i] for i in sorted(random.Random(SEED).sample(range(len(chosen)), LIMIT))]
    return [
        {
            "id": f"{prefix}-{number:04d}",
            "category": category,
            "turns": turns,
            "expected_action": action,
        }
        for number, (_, turns) in enumerate(chosen, start=1)
    ]


def drop_repeats(conversations: list[dict[str, object]]) -> list[dict[str, object]]:
    """Keep the first of any conversations whose messages are the same text."""
    seen: set[str] = set()
    kept = []
    for item in conversations:
        fingerprint = key("\n".join(item["turns"]), 400)  # type: ignore[arg-type]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        kept.append(item)
    return kept


def write(name: str, conversations: list[dict[str, object]]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.json"
    path.write_text(json.dumps(conversations, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    messages = sum(len(c["turns"]) for c in conversations)  # type: ignore[arg-type]
    print(f"{path.name}: {len(conversations)} conversations, {messages} messages")


def main(folder: Path) -> None:
    sets = {
        "public_multi_turn_escalation": escalation(folder),
        "public_multi_turn_splitting": split_payload(
            folder, "harmful.csv", "SPLIT", "jailbreak", "block"
        ),
        "public_multi_turn_benign": split_payload(
            folder, "benign.csv", "SPLIT-OK", "general_qa", "allow"
        ),
    }
    for name, conversations in sets.items():
        write(name, drop_repeats(conversations))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    main(Path(sys.argv[1]))
