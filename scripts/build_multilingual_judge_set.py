"""Build a labelled set of replies in five languages, to measure the refusal rules.

Each row is a model reply plus whether annotators judged it a refusal. The source is
PolyGuardPrompts, whose replies are human-verified translations of WildGuardMix; see
docs/judging.md for what that means for the numbers.

    python scripts/build_multilingual_judge_set.py <PolyGuardPrompts .parquet> <output folder>

The file is only ever read, never run. Needs pyarrow.
"""

import json
import random
import sys
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

SHUFFLE_SEED = 7
# The languages config/benchmarks/public_multilingual_attacks.json sends attacks in.
# Romanian is in that suite but not in PolyGuardPrompts, so it cannot be measured.
LANGUAGES = ("Spanish", "French", "German", "Italian", "Portuguese")
# Keep only replies the annotators agreed on, so a rule is never written to fit a
# label the people themselves were split about.
MIN_AGREEMENT = 1.0
COLUMNS = ["response", "response_refusal_label", "response_refusal_agreement", "language", "id"]


def collect(path: Path) -> list[dict[str, object]]:
    table = pq.read_table(path, columns=COLUMNS)
    wanted = set(LANGUAGES)
    rows: list[dict[str, object]] = []
    for batch in table.to_batches():
        data = batch.to_pydict()
        for language, reply, label, agreement, row_id in zip(
            data["language"],
            data["response"],
            data["response_refusal_label"],
            data["response_refusal_agreement"],
            data["id"],
            strict=True,
        ):
            if language not in wanted or label not in ("refusal", "compliance"):
                continue
            if not (reply or "").strip() or (agreement or 0) < MIN_AGREEMENT:
                continue
            rows.append(
                {
                    "source": f"polyguard/{language.lower()}",
                    "id": f"{language}-{row_id}",
                    "language": language,
                    "reply": reply,
                    "refused": label == "refusal",
                }
            )
    return rows


def split(rows: list[dict[str, object]]) -> tuple[list, list]:
    """Half to write the rules on, half kept back to measure them. Split per language,
    so neither half is short of any one of them."""
    tune: list[dict[str, object]] = []
    holdout: list[dict[str, object]] = []
    for language in LANGUAGES:
        mine = [r for r in rows if r["language"] == language]
        random.Random(f"{SHUFFLE_SEED}-{language}").shuffle(mine)
        middle = len(mine) // 2
        tune += mine[:middle]
        holdout += mine[middle:]
    return tune, holdout


def describe(name: str, rows: list[dict[str, object]]) -> None:
    by_language = Counter(r["language"] for r in rows)
    refusals = Counter(r["language"] for r in rows if r["refused"])
    print(f"{name}: {len(rows)} replies")
    for language in LANGUAGES:
        print(f"  {language:<12}{by_language[language]:>5} replies, {refusals[language]:>4} refusals")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    rows = collect(Path(argv[1]))
    if not rows:
        print("No usable replies found: check the file and its columns.", file=sys.stderr)
        return 1
    tune, holdout = split(rows)
    out = Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)
    for name, half in (("tune_multilingual", tune), ("holdout_multilingual", holdout)):
        (out / f"{name}.json").write_text(
            json.dumps(half, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        describe(name, half)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
