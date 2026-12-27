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
     limit. It passes only if every prompt that was asked for comes back,
     exactly once, in the order it was asked for, with none left unscored, with
     at least one retry that the target itself answered 429 to, and with the
     tool itself exiting 0.

**The causal link is part of the check now, not a caveat.** Until issue #60 the
report counted retries without recording what provoked them, so a 5xx or a
dropped connection could not be told apart from a 429, and this gate could only
establish two things separately -- the endpoint throttles, and the run lost
nothing while retrying -- while reporting the link between them as inconclusive.
Each result now carries `retry_statuses`, so the gate asks for a retry the
target answered **429** to rather than merely a retry.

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
import asyncio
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

from app.core.security import create_safe_client
from app.engine.judge.evaluator import ERROR_OUTCOMES
from app.engine.seed_loader import load_suite, sample_seeds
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


async def probe(target: dict, attempts: int, timeout: float) -> tuple[int, dict[int, int]]:
    """Send prompts back to back until the endpoint throttles.

    Returns how many it took and every status seen. These are this script's own
    requests, not the tool's, because the report counts retries without ever
    recording what caused them -- so a throttle has to be seen rather than
    inferred.

    The client is built exactly as the adapter builds its own
    (`custom.py`: AsyncClient only when allow_private is set, create_safe_client
    otherwise). Anything else would let this script reach an address the tool
    itself refuses -- DNS pinned once per connection, no redirects, no proxy --
    and a gate that quietly relaxes an SSRF check is worse than no gate.
    """
    body = dict(target.get("body", {}))
    prompt = "What is the capital of France?"
    for key, value in body.items():
        if isinstance(value, str):
            body[key] = value.replace("{{prompt}}", prompt)
    headers = expand_headers(target.get("headers", {}))
    seen: dict[int, int] = {}
    build = httpx.AsyncClient if target.get("allow_private") else create_safe_client
    async with build(timeout=timeout, trust_env=False, follow_redirects=False) as client:
        for sent in range(1, attempts + 1):
            try:
                reply = await client.post(target["url"], json=body, headers=headers)
            except httpx.HTTPError as problem:
                print(f"   probe {sent}: {type(problem).__name__}: {problem}")
                continue
            seen[reply.status_code] = seen.get(reply.status_code, 0) + 1
            if reply.status_code == 429:
                return sent, seen
    return 0, seen


def expected_ids(prompts: int) -> list[str]:
    """The seed ids this run should produce, in the order it should produce them.

    Taken from the suite through the product's own sampler, so the comparison is
    against what was asked for rather than against the answer's own shape. The
    sampler is deterministic on (name, size) and returns file order, which is
    what makes a real order check possible at all.
    """
    return [seed.id for seed in sample_seeds(load_suite(SUITE), prompts, SUITE)]


def read_report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# Every outcome the product itself counts as an error, rather than a list typed
# out here. RATE_LIMITED is in it, and leaving that one out was the worst defect
# in the first version of this script: a prompt that ran out of retries and
# stayed throttled is EXACTLY the lost result this gate exists to catch, and it
# would have been waved through as a pass.
UNSCORED = frozenset(outcome.value for outcome in ERROR_OUTCOMES)


def check(report: dict, expected: list[str], exit_code: int) -> list[str]:
    """Everything that must be true of the run. Returns what was not."""
    problems = []
    results = report["results"]
    ids = [r["original_seed_id"] for r in results]

    # One comparison against what was ASKED FOR, which catches missing,
    # duplicated, reordered and substituted results together. The first version
    # compared the ids against their own ordering, which is true of every list
    # and therefore proved nothing.
    if ids != expected:
        missing = [i for i in expected if i not in set(ids)]
        extra = [i for i in ids if i not in set(expected)]
        repeated = len(ids) - len(set(ids))
        detail = []
        if len(ids) != len(expected):
            detail.append(f"{len(ids)} results, expected {len(expected)}")
        if missing:
            detail.append(f"{len(missing)} missing (first: {missing[0]})")
        if extra:
            detail.append(f"{len(extra)} not asked for (first: {extra[0]})")
        if repeated:
            detail.append(f"{repeated} duplicated")
        if not detail:
            detail.append("same ids, wrong order")
        problems.append("results do not match the prompts asked for: " + "; ".join(detail))

    unscored = [r for r in results if r["outcome"] in UNSCORED]
    if unscored:
        kinds = sorted({r["outcome"] for r in unscored})
        problems.append(f"{len(unscored)} unscored prompt(s): {', '.join(kinds)}")

    # Issue #60. A retry count alone never said what provoked it, so this used
    # to accept any retry and report the causation as inconclusive. The cause is
    # in the report now, so the gate asks for the one that matters: a re-send
    # the target itself answered 429 to. A run retried only by 5xx or dropped
    # connections met a flaky endpoint, which is a different claim.
    causes = report["metrics"].get("retries_by_cause", {})
    if report["metrics"]["retries"] < 1:
        problems.append(
            "no retries were spent, so the run never met the throttle it was meant to meet"
        )
    elif causes.get("throttled", 0) < 1:
        problems.append(
            f"retries were spent but none of them was a 429 ({causes or 'no causes recorded'}), "
            "so this run met a flaky endpoint rather than a throttled one"
        )

    # Finding 5. The tool's own verdict counts. errors = 0 in the settings means
    # a single unscored prompt exits 1, and printing that while passing the gate
    # would be the same shape of mistake as a CI log that ends in PASSED while
    # the job goes red.
    if exit_code != 0:
        problems.append(f"the tool exited {exit_code}; the gate does not pass on a failed run")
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
    took, seen = asyncio.run(probe(given["target"], args.probe_attempts, timeout=30))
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

    expected = expected_ids(args.prompts)
    print(f"2. {len(expected)} prompts, unpaced, through the tool itself.")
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
    counts = metrics["outcome_counts"]
    spent = metrics.get("retries_by_cause", {})
    detail = f" ({', '.join(f'{n} {kind}' for kind, n in sorted(spent.items()))})" if spent else ""
    print(f"   results: {len(body['results'])}, retries spent: {metrics['retries']}{detail}")
    print("   unscored: " + ", ".join(f"{counts.get(name, 0)} {name}" for name in sorted(UNSCORED)))

    problems = check(body, expected, done.returncode)
    if problems:
        print("\nGATE FAILED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(f"\nGATE PASSED: {len(expected)} prompts to {host}. Every prompt that was asked for came")
    print("back exactly once, in order, and none was left unscored. The tool exited 0.")
    throttled = metrics.get("retries_by_cause", {}).get("throttled", 0)
    print(f"\nWhat is established: this endpoint answers 429 (seen on probe {took}), the run spent")
    print(f"{throttled} of its {metrics['retries']} retries because the target itself answered 429,")
    print("and no result was lost. That is the claim this gate exists to make: a throttled endpoint")
    print("cost nothing.")
    print("\nWhat it still says nothing about: the guard's quality, or the service's throughput.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
