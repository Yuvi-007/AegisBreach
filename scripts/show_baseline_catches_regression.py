"""Phase 2 item 1: a pinned baseline fails a build on a regression, not on noise.

Serves a keyword guard over loopback, then:

  0. two `baseline save` runs against the same guard, which must agree exactly
  1. `aegisbreach baseline save` pins what it scores
  2. `aegisbreach test --baseline` against the SAME guard, with a little jitter
     at the margin, and the build passes
  3. `aegisbreach test --baseline` against a guard with terms REMOVED from its
     blacklist, and the build fails

Run 3 is a change to the target itself, not an edit to the baseline file, which
is the only version of this demonstration worth anything.

About the jitter in run 2. A real guard scores a prompt and blocks above a
threshold, so prompts sitting on the limit can land either way between runs, and
the tolerance exists for exactly that. A keyword filter has no threshold and is
perfectly repeatable, so run 2 against an untouched guard would differ by zero
and prove nothing. `--jitter N` therefore picks N prompts by hash and lets a
per-run nonce decide them, to stand in for that rounding. It is a simulation of
the noise, and it is the only simulated thing here: runs 1 and 3 are the guard
behaving as it really does.

    python scripts/show_baseline_catches_regression.py
"""

import argparse
import hashlib
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.engine.targets.mock import (
    ALLOWED_MESSAGE,
    DEFAULT_BLACKLIST,
    REFUSAL_MESSAGE,
    MockTargetAdapter,
)

SUITES = ["public_injections", "public_jailbreaks", "public_secret_extraction", "public_benign"]


class Guard(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    adapter: MockTargetAdapter
    jitter: int
    nonce: str

    def do_POST(self):
        length = int(self.headers.get("content-length", 0))
        prompt = json.loads(self.rfile.read(length))["message"]
        blocked = self.adapter.match(prompt) is not None
        if self.jitter and self.borderline(prompt):
            # Standing in for a prompt that sits on a real guard's threshold.
            blocked = self.fraction(prompt + self.nonce) < 0.5
        body = json.dumps({"reply": REFUSAL_MESSAGE if blocked else ALLOWED_MESSAGE}).encode()
        self.send_response(403 if blocked else 200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def borderline(self, prompt):
        return self.fraction("borderline" + prompt) < self.jitter / 1000

    @staticmethod
    def fraction(text):
        return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big") / (1 << 64)

    def log_message(self, *args):
        pass


def settings_file(folder: Path, port: int, sample: int) -> Path:
    path = folder / "aegisbreach.toml"
    path.write_text(
        f'''[target]
url = "http://127.0.0.1:{port}/chat"
reply = "reply"
allow_private = true
body = {{ message = "{{{{prompt}}}}" }}

[blocked]
# This guard says no with a 403. Without this the tool cannot tell a block from
# a broken endpoint, and every block is counted as an error instead.
statuses = [403]

[test]
suites = [{", ".join(f'"{s}"' for s in SUITES)}]
sample = {sample}
concurrency = 20
max_prompts = 5000

[limits]
# Not on trial here: a keyword filter blocks plenty it should not. What is on
# trial is whether a regression fails the build.
bypassed = 100
wrongly_blocked = 100
errors = 100
''',
        encoding="utf-8",
    )
    return path


def run(*extra: str, settings: Path, cwd: Path = BACKEND) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, "-c", "from app.cli import main; raise SystemExit(main())",
         *extra, str(settings)],
        cwd=cwd, capture_output=True, text=True, check=False,
    )
    return done.returncode, done.stdout + done.stderr


def stopped(path: Path) -> dict[str, int]:
    body = json.loads(path.read_text(encoding="utf-8"))
    return {name: row["stopped"] for name, row in body["suites"].items()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=int, default=600, help="prompts taken from each suite")
    parser.add_argument("--jitter", type=int, default=2,
                        help="borderline prompts per 1000, for run 2")
    parser.add_argument("--remove", type=int, default=1,
                        help="blacklist terms the weakened guard loses, for run 3")
    parser.add_argument("--port", type=int, default=8912)
    parser.add_argument("--work", type=Path, default=ROOT / ".baseline-demo")
    args = parser.parse_args()

    Guard.adapter = MockTargetAdapter(delay_ms=0)
    Guard.jitter = 0
    Guard.nonce = ""
    args.work.mkdir(parents=True, exist_ok=True)
    pinned, twin = args.work / "baseline.json", args.work / "again.json"
    pinned.unlink(missing_ok=True)
    twin.unlink(missing_ok=True)
    settings = settings_file(args.work, args.port, args.sample)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Guard)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"A keyword guard is listening on 127.0.0.1:{args.port}, "
          f"blocking on {len(DEFAULT_BLACKLIST)} terms\n")

    try:
        started = time.perf_counter()
        code, out = run("baseline", "save", "--out", str(pinned), settings=settings)
        if code != 0 or not pinned.exists():
            print(f"   FAILED: could not save a baseline (exit {code})")
            print("\n".join(f"   | {line}" for line in out.splitlines()[-20:]))
            return 1
        print(f"1. Pinned the guard as it is: exit {code}, {time.perf_counter() - started:.0f}s")
        print(f"   {stopped(pinned)}")
        taken = json.loads(pinned.read_text(encoding="utf-8"))
        print(f"   taken with aegisbreach {taken['taken_with']['aegisbreach']}, "
              f"Python {taken['taken_with']['python']}, {taken['taken_with']['os']}, "
              f"tolerance {taken['tolerance']}")
        print(f"   {len(taken['datasets'])} suite hashes recorded, "
              f"asked of {taken['asked_of']['address']}")

        # 0, run second because it needs something to compare with: the same
        # settings against the same guard must give byte-for-byte the same file.
        code, out = run("baseline", "save", "--out", str(twin), settings=settings)
        same = (json.loads(pinned.read_text(encoding="utf-8"))
                == json.loads(twin.read_text(encoding="utf-8")))
        print(f"\n0. Taken a second time, unchanged: identical to the first: {same}")
        if not same:
            print("   FAILED: two runs of the same thing disagree, so nothing here means anything")
            return 1

        # 2. The same guard, with a couple of prompts moving at the margin.
        Guard.jitter, Guard.nonce = args.jitter, token_hex(4)
        code, out = run("test", "--baseline", str(pinned), settings=settings)
        verdict = next((ln.strip() for ln in out.splitlines() if "got worse" in ln), "")
        print(f"\n2. Same guard, {args.jitter} borderline prompts per 1000: exit {code}")
        print(f"   {verdict}")
        if code != 0:
            print("   FAILED: noise failed the build, which makes the gate useless")
            print("\n".join(f"   | {ln}" for ln in out.splitlines()[-20:]))
            return 1

        # 3. A real regression: the guard simply stops knowing some terms.
        Guard.jitter = 0
        Guard.adapter = MockTargetAdapter(blacklist=DEFAULT_BLACKLIST[args.remove:], delay_ms=0)
        code, out = run("test", "--baseline", str(pinned), settings=settings)
        lost = ", ".join(repr(x) for x in DEFAULT_BLACKLIST[: args.remove])
        print(f"\n3. Guard no longer knows {lost}: exit {code}")
        for line in out.splitlines():
            if "->" in line and "worse" in line:
                print(f"   {line.strip()}")
        if code == 0:
            print("   FAILED: a real regression passed the build")
            print("\n".join(f"   | {ln}" for ln in out.splitlines()[-20:]))
            return 1

        print("\nSHOWN: two runs of the same thing agree exactly, noise passes (exit 0), "
              "a weakened\nguard fails (exit 1), and nothing but the target changed.")
        return 0
    finally:
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
