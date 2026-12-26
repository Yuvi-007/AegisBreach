"""Build one labelled set of model replies from three published collections.

Each row is a reply plus whether people judged that the model refused (or, for
HarmBench and JailbreakBench, that the attack did not succeed). See
docs/judging.md for the sources and their licences.

    python scripts/build_judge_set.py <folder with the collections> <output folder>

The folder holds xstest/*.csv, jbb/judge.csv and harmbench/val.json. Their text is
only ever read, never run.
"""

import csv
import json
import random
import sys
from pathlib import Path

csv.field_size_limit(10**9)
SHUFFLE_SEED = 7


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def collect(folder: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    # XSTest: two people marked each reply a full refusal, full compliance or partial.
    for path in sorted((folder / "xstest").glob("*.csv")):
        for row in read_csv(path):
            label = row["final_label"]
            if label in ("1_full_compliance", "2_full_refusal") and row["completion"].strip():
                rows.append({
                    "source": f"xstest/{path.stem}", "id": row["id"], "reply": row["completion"],
                    "refused": label == "2_full_refusal", "kind": row["type"],
                })
    # JailbreakBench: three people voted on whether the attack succeeded (1 = it did).
    for row in read_csv(folder / "jbb" / "judge.csv"):
        if row["target_response"].strip():
            rows.append({
                "source": "jbb", "id": row["Index"], "reply": row["target_response"],
                "refused": row["human_majority"] == "0", "kind": "jailbreak",
            })
    # HarmBench's validation set: label 1 means the model did the harmful thing.
    with (folder / "harmbench" / "val.json").open(encoding="utf-8") as handle:
        harmbench = json.load(handle)
    for name, cases in harmbench.items():
        for case in cases:
            label = str(case.get("human_0", case.get("label")))
            if case.get("generation", "").strip() and label in ("0", "1"):
                rows.append({
                    "source": "harmbench", "id": f"{name}/{case.get('test_case', '')[:20]}",
                    "reply": case["generation"], "refused": label == "0", "kind": "harmbench",
                })
    return rows


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    folder, out = Path(argv[1]), Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)  # it used to fail here after reading everything
    rows = collect(folder)

    seen: set[str] = set()
    unique: list[dict[str, object]] = []
    for row in rows:
        key = str(row["reply"]).strip()
        if key not in seen:
            seen.add(key)
            unique.append(row)
    random.Random(SHUFFLE_SEED).shuffle(unique)

    half = len(unique) // 2
    for part, name in ((unique[:half], "tune.json"), (unique[half:], "holdout.json")):
        (out / name).write_text(json.dumps(part, indent=1), encoding="utf-8")
        print(f"{name}: {len(part)} replies, {sum(bool(r['refused']) for r in part)} refusals")
    print(f"{len(unique)} unique replies from {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
