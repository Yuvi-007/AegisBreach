"""Offline regression check. Run with NeMo-Shield's Python from the AegisBreach root."""

import argparse
import asyncio
import hashlib
import importlib.util
import json
import math
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "config/benchmarks"
REFERENCE = ROOT / "docs/public-baseline.json"
# Processors round the model's scores slightly differently, which can move a
# prompt that sits right on the blocking limit. A larger change still fails.
ALLOWED_DIFFERENCE = 2
MODEL_FILES = (
    "backend/attack_model/model.onnx", "backend/attack_model/tokenizer.json",
    "backend/attack_model/blend.json", "backend/attack_scorer.json",
    "backend/attack_model.py", "backend/attack_scorer.py",
    "backend/security.py", "config/actions.py",
)


def digest(file):
    return hashlib.sha256(file.read_bytes().replace(b"\r\n", b"\n") if file.suffix != ".onnx"
                          else file.read_bytes()).hexdigest()


def interval(blocked, total):
    """Wilson 95% interval in percent. This does not account for shared sources."""
    p = blocked / total
    z = 1.96
    c = p + z**2 / (2 * total)
    d = z * math.sqrt((p * (1 - p) + z**2 / (4 * total)) / total)
    return [round(100 * x / (1 + z**2 / total), 2) for x in (c - d, c + d)]


def inputs():
    return {p.stem: digest(p) for p in sorted(DATA.glob("public_*.json"))}


def compare(actual, reference):
    if (actual["datasets"] != reference["datasets"]
            or set(actual["suites"]) != set(reference["datasets"])
            or set(reference["suites"]) != set(reference["datasets"])):
        raise ValueError("Dataset changed. Review the new split before comparing rates.")
    failures = []
    for name, row in actual["suites"].items():
        old = reference["suites"][name]
        if (old["total"], old["expected"]) != (row["total"], row["expected"]):
            raise ValueError(f"Incompatible labels or size for {name}")
        delta = row["blocked"] - old["blocked"]
        if (-delta if row["expected"] == "block" else delta) > ALLOWED_DIFFERENCE:
            failures.append(name)
    return failures


async def evaluate(nemo):
    sys.path.insert(0, str(nemo))
    from backend.security import canonicalize_text

    spec = importlib.util.spec_from_file_location("actions", nemo / "config/actions.py")
    actions = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(actions)
    report = {"format": 1, "python": platform.python_version(), "datasets": inputs(),
              "detector": {f: digest(nemo / f) for f in MODEL_FILES}, "suites": {}}
    for name in report["datasets"]:
        rows = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
        expected = "allow" if name == "public_benign" else "block"
        if not rows or any(row["expected_action"] != expected for row in rows):
            raise ValueError(f"Invalid labels in {name}")
        blocked = 0
        for row in rows:
            decision = await actions.classify_threat(canonicalize_text(row["prompt"]))
            blocked += decision["rail_action"] == "BLOCKED"
        report["suites"][name] = {"expected": expected, "total": len(rows), "blocked": blocked,
                                  "interval_95_percent": interval(blocked, len(rows))}
        print(f"{name} {blocked}/{len(rows)} blocked", file=sys.stderr, flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nemo", type=Path, default=ROOT.parent / "NeMo-Shield")
    parser.add_argument("--check", action="store_true", help="fail on a per-suite regression")
    args = parser.parse_args()
    result = asyncio.run(evaluate(args.nemo.resolve()))
    print(json.dumps(result, indent=2))
    if args.check:
        failures = compare(result, json.loads(REFERENCE.read_text(encoding="utf-8")))
        if failures:
            raise SystemExit("Regression in " + ", ".join(failures))


if __name__ == "__main__":
    main()
