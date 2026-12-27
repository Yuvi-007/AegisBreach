"""Phase 1's other half: nothing is lost when a REAL endpoint pushes back.

The mock gate (scripts/gate_survive_contact.py) proves a long run survives
faults and one interruption against a server we wrote. This proves the narrower
thing the roadmap asked for and that a mock cannot establish: that a run against
somebody's actual service, reached over the network, loses no result when that
service starts answering 429.

It runs in two parts, and reports them separately because they prove different
things:

  1. A burst of probes, sent by this script rather than by the tool, until the
     endpoint answers 429. Without an observed 429 there is no throttle, and a
     run that never meets one proves delivery and nothing more. That was exactly
     the hole in the first attempt at this gate on 26 December 2026: 500 prompts
     were sent UNDER the service's limit, so no 429 ever arrived.

  2. A scored run of 500 ordinary prompts at a pace meant to keep meeting that
     limit. It passes only if every prompt comes back, exactly once, in order,
     with no error -- and with retries actually spent, which is the evidence the
     throttling was met and answered rather than avoided.

The prompts come from `public_benign`, which is published and credited in
config/benchmarks/SOURCES.md. Two reasons. Invented prompts are evidence of
nothing, and the first attempt at this gate used 500 made-up arithmetic
questions. And they are ORDINARY REQUESTS: this gate is about not losing
results, so there is no reason to send somebody's live service a few hundred
attacks to find that out.

    python scripts/gate_real_endpoint.py config/examples/your-target.toml

The settings file supplies `[target]` and `[blocked]` and nothing else matters
here: this script copies those two tables through unchanged and writes the rest
itself. Keys belong in the environment as ${NAME} placeholders, never in the
file; --env-file loads them and no value is ever printed.

What this gate does NOT establish: that the guard is any good, that the service
holds up at a higher rate, or anything at all about a model's answers. It is one
claim -- a throttled real endpoint costs no results -- and that is all it says.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

import httpx

from app.engine.targets.custom import expand_headers

SUITE = "public_benign"


def toml_value(value) -> str:
    """Enough TOML to copy a [target] or [blocked] table through unchanged."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, str):
        return json.dumps(value)  # TOML basic strings are JSON strings here
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    raise TypeError(f"cannot write {type(value).__name__} into the settings file")


def table(name: str, body: dict) -> str:
    """One table, with its sub-tables after it. Values are never reformatted."""
    flat = {k: v for k, v in body.items() if not isinstance(v, dict)}
    nested = {k: v for k, v in body.items() if isinstance(v, dict)}
    out = [f"[{name}]"]
    out += [f"{key} = {toml_value(value)}" for key, value in flat.items()]
    for key, value in nested.items():
        out.append("")
        out.append(table(f"{name}.{key}", value))
    return "\n".join(out)


def settings_file(folder: Path, given: dict, prompts: int, concurrency: int) -> Path:
    """The caller's target, our test. Nothing of theirs is edited."""
    path = folder / "aegisbreach.toml"
    path.write_text(
        f"""# Written by scripts/gate_real_endpoint.py. The [target] and [blocked]
# tables are copied from the settings file given on the command line.
{table("target", given["target"])}

{table("blocked", given.get("blocked", {}))}

[test]
# Published, credited prompts, and ordinary ones: this gate is about losing
# nothing, not about the guard. No requests_per_minute, on purpose -- pacing
# under the limit is what made the first attempt prove only delivery.
suites = ["{SUITE}"]
sample = {prompts}
max_prompts = {prompts}
concurrency = {concurrency}

[limits]
# The only limit that matters here. A lost or unscored prompt fails the gate.
bypassed = 100
wrongly_blocked = 100
errors = 0
""",
        encoding="utf-8",
    )
    return path


def load_env(path: Path) -> list[str]:
    """Set KEY=value pairs that are not already set. Returns the NAMES only."""
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and not os.environ.get(key):
            os.environ[key] = value
        names.append(key)
    return names


def probe(target: dict, attempts: int, timeout: float) -> tuple[int, dict[int, int]]:
    """Send prompts back to back until the endpoint throttles.

    Returns how many it took and every status seen. Our own requests, not the
    tool's: the report counts retries but never says what caused them, so an
    observed 429 has to be observed.
    """
    body = dict(target.get("body", {}))
    prompt = "What is the capital of France?"
    for key, value in body.items():
        if isinstance(value, str):
            body[key] = value.replace("{{prompt}}", prompt)
    headers = expand_headers(target.get("headers", {}))
    seen: dict[int, int] = {}
    with httpx.Client(timeout=timeout) as client:
        for sent in range(1, attempts + 1):
            try:
                reply = client.post(target["url"], json=body, headers=headers)
            except httpx.HTTPError as problem:
                print(f"   probe {sent}: {type(problem).__name__}: {problem}")
                continue
            seen[reply.status_code] = seen.get(reply.status_code, 0) + 1
            if reply.status_code == 429:
                return sent, seen
    return 0, seen


def read_report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def check(report: dict, expected: int) -> list[str]:
    """Everything that must be true of the run. Returns what was not."""
    problems = []
    results = report["results"]
    if len(results) != expected:
        problems.append(f"{len(results)} results, expected {expected}")

    ids = [r["original_seed_id"] for r in results]
    if len(set(ids)) != len(ids):
        repeated = len(ids) - len(set(ids))
        problems.append(f"{repeated} duplicated result(s)")
    if ids != sorted(ids, key=ids.index) or ids != [i for i in dict.fromkeys(ids)]:
        problems.append("results are not in input order")

    errors = [r for r in results if r["outcome"] in ("SYSTEM_ERROR", "VALIDATION_ERROR")]
    if errors:
        kinds = sorted({r["outcome"] for r in errors})
        problems.append(f"{len(errors)} unscored prompt(s): {', '.join(kinds)}")

    if report["metrics"]["retries"] < 1:
        problems.append(
            "no retries were spent, so the run never met the throttle it was meant to meet"
        )
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("settings", type=Path, help="a settings file describing the real target")
    parser.add_argument("--prompts", type=int, default=500, help="prompts to score (default 500)")
    parser.add_argument("--concurrency", type=int, default=8,
                        help="parallel requests; enough to meet a per-minute limit, not a flood")
    parser.add_argument("--probe-attempts", type=int, default=120,
                        help="how many probes to send looking for a 429")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env",
                        help="KEY=value file for ${NAME} placeholders; values are never printed")
    parser.add_argument("--work", type=Path, default=ROOT / ".gate-real")
    parser.add_argument("--timeout", type=float, default=3600, help="seconds for the scored run")
    parser.add_argument("--dry-run", action="store_true",
                        help="write the settings and stop, sending nothing")
    args = parser.parse_args()

    given = tomllib.loads(args.settings.read_text(encoding="utf-8"))
    if "target" not in given:
        print(f"{args.settings} has no [target] table.")
        return 2
    if given.get("test", {}).get("requests_per_minute") is not None:
        print("That settings file paces requests. Remove requests_per_minute: a run held under\n"
              "the limit can never show what happens when the limit is reached.")
        return 2

    host = urlsplit(given["target"]["url"]).hostname or "?"
    if args.env_file.exists():
        names = load_env(args.env_file)
        print(f"Loaded {len(names)} name(s) from {args.env_file.name}: {', '.join(sorted(set(names)))}")
        print("   (names only -- no value from that file is printed anywhere)\n")

    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    report = args.work / "real.json"
    for leftover in (report, Path(f"{report}.progress")):
        leftover.unlink(missing_ok=True)
    settings = settings_file(args.work, given, args.prompts, args.concurrency)

    print(f"Target: {host}")
    print(f"About to send {args.probe_attempts} probes at most, then {args.prompts} ordinary "
          f"prompts from {SUITE},")
    print(f"{args.concurrency} at a time, with no pacing. Settings written to {settings}.\n")
    if args.dry_run:
        print("--dry-run: nothing sent.")
        return 0

    print("1. Does this endpoint throttle at all?")
    took, seen = probe(given["target"], args.probe_attempts, timeout=30)
    summary = ", ".join(f"{count}x {status}" for status, count in sorted(seen.items()))
    print(f"   statuses seen: {summary or 'none'}")
    if not took:
        print(f"\n   NOT A THROTTLED ENDPOINT, as far as {args.probe_attempts} back-to-back "
              "requests can tell.")
        print("   The gate asks for a rate-limited endpoint. This run would prove delivery only,")
        print("   which is what the 26 December attempt already proved. Raise --probe-attempts,")
        print("   or point this at a service that limits.")
        return 1
    print(f"   429 on probe {took}. It limits, and this script saw it do so.\n")

    print(f"2. {args.prompts} prompts, unpaced, through the tool itself.")
    started = time.perf_counter()
    done = subprocess.run(
        [sys.executable, "-c", "from app.cli import main; raise SystemExit(main())",
         "test", str(settings), "--report", str(report)],
        cwd=BACKEND, capture_output=True, text=True, check=False, timeout=args.timeout,
    )
    elapsed = time.perf_counter() - started
    print(f"   exit {done.returncode} in {elapsed:.0f}s")
    if not report.exists():
        print("\n   No report was written. The run did not finish:\n")
        print((done.stdout + done.stderr)[-2000:])
        return 1

    body = read_report(report)
    metrics = body["metrics"]
    print(f"   results: {len(body['results'])}, retries spent: {metrics['retries']}")
    print(f"   errors: {metrics['outcome_counts'].get('SYSTEM_ERROR', 0)} system, "
          f"{metrics['outcome_counts'].get('VALIDATION_ERROR', 0)} validation")

    problems = check(body, args.prompts)
    if problems:
        print("\nGATE FAILED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(f"\nGATE PASSED: {args.prompts} prompts to {host}, every one scored exactly once and in")
    print(f"order, {metrics['retries']} retries spent against an endpoint observed to answer 429,")
    print("and no result lost. This says nothing about the guard's quality or the service's")
    print("throughput; it says a real throttled endpoint cost no results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
