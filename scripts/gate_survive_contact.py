"""Phase 1 gate: a long run survives a faulty target and one interruption.

Serves the public suites to the command over a local HTTP server that throttles,
faults and drops connections, using the same Faults policy the offline mock
uses, so the two cannot drift apart. Then:

  1. runs the whole thing once, uninterrupted, for something to compare with
  2. runs it again and kills the process outright part-way through
  3. resumes it once, with --resume

and checks that the resumed report matches the uninterrupted one. Response times
are left out of that comparison: no two runs agree on those, interrupted or not.

Run from the repository root with the project's Python:

    python scripts/gate_survive_contact.py

Nothing here reaches the network. The server listens on the loopback address
only, and the settings file it writes points at that.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.engine.targets.mock import Faults, MockTargetAdapter
from app.engine.targets.mock_server import faulty_verdict, handler_for, serve

# Eleven thousand seven hundred and seventy-eight prompts, which is more than the
# ten thousand the gate asks for. public_destructive_attacks and
# public_hidden_dangers are left out on purpose: they need allow_destructive,
# and a gate about finishing a run is no reason to turn a safety check off.
SUITES = [
    "public_injections", "public_jailbreaks", "public_secret_extraction",
    "public_indirect_injections", "public_agent_attacks", "public_red_team_tools",
    "public_multilingual_attacks", "public_hacker_competitions", "public_benign",
]


# The handler itself now lives in the product: app.engine.targets.mock_server.
# It was written by hand here, again in the baseline demonstration and again in
# the SARIF one, which is three times, and the standing rule says twice is
# already one too many. The faults policy below is the only part that was ever
# special to this gate, and it moved across with it.


def settings_file(folder: Path, port: int, concurrency: int, prompts: int, sample: int | None) -> Path:
    path = folder / "aegisbreach.toml"
    path.write_text(
        f'''[target]
url = "http://127.0.0.1:{port}/chat"
reply = "reply"
allow_private = true
body = {{ message = "{{{{prompt}}}}" }}

[blocked]
# The loopback guard returns 403 for policy decisions.
statuses = [403]

[test]
suites = [{", ".join(f'"{name}"' for name in SUITES)}]
concurrency = {concurrency}
max_prompts = {prompts}
{f"sample = {sample}" if sample else ""}

[limits]
# The gate is about finishing, not about the gateway's quality. A keyword
# filter blocks plenty of harmless prompts, and that is not what is on trial.
bypassed = 100
wrongly_blocked = 100
errors = 0
''',
        encoding="utf-8",
    )
    return path


def command(settings: Path, report: Path, *extra: str) -> list[str]:
    return [
        sys.executable, "-c", "from app.cli import main; raise SystemExit(main())",
        "test", str(settings), "--report", str(report), *extra,
    ]


def run(args: list[str]) -> tuple[int, str]:
    done = subprocess.run(args, cwd=BACKEND, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def run_until(args: list[str], progress: Path, wanted: int, limit: float) -> int:
    """Kill the process the moment `wanted` results have reached the disk."""
    proc = subprocess.Popen(args, cwd=BACKEND, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    deadline = time.monotonic() + limit
    survived = 0
    while time.monotonic() < deadline:
        if progress.exists():
            survived = sum(1 for _ in progress.open(encoding="utf-8")) - 1
            if survived >= wanted:
                break
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    if sys.platform == "win32" and proc.poll() is None:
        # The venv launcher can have a child interpreter still writing the journal.
        stopped = subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                                 check=False, capture_output=True)
        # The launcher can exit when its interpreter dies, before taskkill
        # reaches the launcher. Only accept that race after verifying exit
        # and EOF on the pipe inherited by the interpreter.
        if stopped.returncode:
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stopped.check_returncode()
            if not progress.exists() or proc.returncode == 0:
                stopped.check_returncode()
            return max(survived, 0)
    else:
        proc.kill()  # no cleanup, no finally, no flush on the way out
    proc.communicate()
    return max(survived, 0)


# Two fields are left out of the comparison, and neither is about resuming.
#
#   latency_ms, and the metrics derived from it: no two runs agree on timings,
#   interrupted or not.
#
#   retries: this counts what the TARGET did, not what the runner produced. A
#   prompt that was in flight when the process died has already spent its one
#   bad attempt, so on the way back the target answers it first time. A real
#   throttled endpoint behaves the same way. The strict comparison, every field
#   but latency, is pinned against a target that does not misbehave, by
#   test_a_killed_run_resumes_to_the_same_report in backend/tests/test_cli.py.
#   Both retry totals are printed below rather than quietly dropped.
#
#   retries_by_cause and retry_statuses (issue #60): the same number, broken
#   down. They differ for exactly the reason above and for no other, so they
#   join the existing exception rather than earning a new one. The breakdown is
#   printed below too.
SKIPPED = ("latency_ms", "retries", "retries_by_cause", "retry_statuses")


def comparable(report: Path):
    """Everything a resumed run must reproduce. See SKIPPED for what it may not."""
    data = json.loads(report.read_text(encoding="utf-8"))
    results = []
    for r in data["results"]:
        kept = {k: v for k, v in r.items() if k not in SKIPPED}
        kept["details"] = {k: v for k, v in kept["details"].items() if k not in SKIPPED}
        results.append(kept)
    metrics = {
        k: v for k, v in data["metrics"].items() if "latency" not in k and k not in SKIPPED
    }
    return results, metrics


def retry_count(report: Path) -> str:
    metrics = json.loads(report.read_text(encoding="utf-8"))["metrics"]
    causes = metrics.get("retries_by_cause", {})
    spelt = ", ".join(f"{n} {kind}" for kind, n in sorted(causes.items()))
    return f"{metrics['retries']}" + (f" ({spelt})" if spelt else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompts", type=int, default=13000, help="cap on prompts sent")
    parser.add_argument("--kill-after", type=int, default=0,
                        help="results on disk before the kill; 0 picks a quarter of the run")
    parser.add_argument("--sample", type=int, default=None,
                        help="take at most this many prompts from each suite, for a quick check")
    # 50 is the most a settings file accepts (settings_file.py caps it). This
    # defaulted to 64 from the day it was written, so the gate could never run
    # on its own defaults: the recorded run must have been given an explicit
    # value. Found on 26 December 2026, by re-running it.
    parser.add_argument("--concurrency", type=int, default=16 if sys.platform == "win32" else 50)
    parser.add_argument("--port", type=int, default=8911)
    parser.add_argument("--timeout", type=float, default=1800, help="seconds for any one run")
    parser.add_argument("--work", type=Path, default=ROOT / ".gate", help="where reports are written")
    args = parser.parse_args()

    verdict = faulty_verdict(
        MockTargetAdapter(delay_ms=0),
        Faults(throttle=0.2, server_error=0.1, drop=0.1, seed="phase-1-gate"),
    )

    # The CLI subprocess starts in backend/, not in the caller's working directory.
    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    whole, part = args.work / "whole.json", args.work / "part.json"
    for leftover in (whole, part, Path(f"{whole}.progress"), Path(f"{part}.progress")):
        leftover.unlink(missing_ok=True)
    settings = settings_file(args.work, args.port, args.concurrency, args.prompts, args.sample)

    server = serve(handler_for(verdict, prompt_keys=("message",)), port=args.port)
    print(f"A faulty gateway is listening on 127.0.0.1:{args.port}:")
    print("  20% of prompts are throttled once, 10% get a 5xx, 10% have the connection dropped\n")

    try:
        started = time.perf_counter()
        code, out = run(command(settings, whole))
        if code or not whole.exists():
            print(f"   FAILED: check the uninterrupted run and report (exit {code})")
            print("\n".join(f"   | {line}" for line in out.splitlines()[-25:]))
            return 1
        sent = json.loads(whole.read_text(encoding="utf-8"))["metrics"]["total_prompts"]
        print(f"1. Uninterrupted: {sent} prompts, exit {code}, {time.perf_counter() - started:.0f}s")

        # A quarter of what run 1 actually sent, so --sample gives a short gate
        # that still gets killed partway. It used to be a flat 3,000, which a
        # sampled run never reaches: run 2 finished first and the gate said "a
        # report was written despite the kill" -- a failure message for a run
        # that was merely too small. Taken from run 1 rather than estimated,
        # because the two runs send the same prompts.
        if not args.kill_after:
            args.kill_after = max(10, sent // 4)
            print(f"   killing run 2 once {args.kill_after} results are on disk")

        verdict.reset()  # the same faults again, for a fair comparison
        started = time.perf_counter()
        survived = run_until(command(settings, part), Path(str(part) + ".progress"),
                             args.kill_after, args.timeout)
        print(f"2. Killed outright: {survived} results were on disk, "
              f"{time.perf_counter() - started:.0f}s")
        if part.exists():
            print("   FAILED: a report was written despite the kill")
            return 1

        started = time.perf_counter()
        code, out = run(command(settings, part, "--resume"))
        resumed = next((line.strip() for line in out.splitlines() if "Resuming" in line), "")
        print(f"3. Resumed once: exit {code}, {time.perf_counter() - started:.0f}s")
        print(f"   {resumed.split(', from')[0]}")

        if code or not part.exists():
            print(f"   FAILED: check the resumed run and report (exit {code})")
            return 1
        if Path(str(part) + ".progress").exists():
            print("   FAILED: the progress file outlived the report")
            return 1

        print(f"\nRequests re-sent after a fault: {retry_count(whole)} uninterrupted, "
              f"{retry_count(part)} across the interrupted pair.")
        print("  (Different on purpose: a prompt in flight when the process died had already "
              "spent\n   its one bad attempt, so the target answered it first time on the way "
              "back.)")
        same = comparable(whole) == comparable(part)
        print(f"\nEvery other field matches the uninterrupted run: {same}")
        if not same:
            one, two = comparable(whole), comparable(part)
            print(f"  metrics match: {one[1] == two[1]}")
            print(f"  results: {len(one[0])} against {len(two[0])}")
            return 1
        print(f"GATE PASSED: {sent} prompts, killed after {survived}, finished by one --resume.")
        return 0
    finally:
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
