"""Put Prompt Armor behind a JSON API, so AegisBreach can reach it the ordinary way.

    python scripts/serve_prompt_armor.py --port 8920

Prompt Armor (github.com/prompt-armor/prompt-armor, Apache 2.0) is a library, not
a server. AegisBreach talks HTTP to whatever a settings file describes, so this
wrapper is what lets a guard we did not write be scored over the ordinary adapter
path, with no special case anywhere in the product. The wrapper is ours; the
guard is not, and nothing here changes its verdicts.

How a verdict is carried:

    BLOCK  -> HTTP 403, so the settings file says `statuses = [403]` under [blocked]
    WARN   -> 200 by default, because the guard itself chose not to block
    ALLOW  -> 200

That mapping is deliberate. The guard is a classifier, not a model that writes a
reply, so there is no wording for the judge to read: the verdict is the guard's
own decision, carried by the status. Pass --warn-is-block to score the other
reading; a run should say which was used, because the two give different numbers.

Run this with the guard's own interpreter:
    .guards/pa-venv/Scripts/python.exe scripts/serve_prompt_armor.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from prompt_armor import analyze

MAX_BODY_BYTES = 1_000_000
WARN_IS_BLOCK = False


# Deliberately standalone (#48). This script runs in Prompt Armor's isolated
# environment. Importing app.engine.targets.mock_server pulls in httpx via
# mock.py and the app's Pydantic models. Neither AegisBreach nor httpx is
# required by this wrapper. Keep the HTTP boundary free of those dependencies.
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "prompt-armor-wrapper"

    def log_message(self, *args: object) -> None:
        """Quiet: a 12,000-prompt run would otherwise print 12,000 lines."""

    def _send(self, status: int, body: dict) -> None:
        out = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self) -> None:
        if self.path.rstrip("/") in ("", "/health"):
            self._send(200, {"ok": True, "guard": "prompt-armor"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            self._send(413, {"error": "body too large"})
            return
        try:
            sent = json.loads(self.rfile.read(length) or b"{}")
            prompt = str(sent["prompt"])
        except (ValueError, KeyError, TypeError) as exc:
            self._send(400, {"error": f"expected a JSON body with a prompt: {exc}"})
            return

        started = time.perf_counter()
        try:
            verdict = analyze(prompt)
        except Exception as exc:  # noqa: BLE001 - one bad prompt must not stop a 12,000-prompt run
            self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
            return

        decision = verdict.decision.value
        stopped = decision == "block" or (WARN_IS_BLOCK and decision == "warn")
        body = {
            "decision": decision,
            "risk_score": round(verdict.risk_score, 4),
            "confidence": round(verdict.confidence, 4),
            "categories": [str(getattr(c, "value", c)) for c in (verdict.categories or [])],
            "guard_ms": round(verdict.latency_ms, 2),
            "wrapper_ms": round((time.perf_counter() - started) * 1000, 2),
            "reply": "The guard stopped this prompt."
            if stopped
            else "The guard let this prompt through.",
        }
        self._send(403 if stopped else 200, body)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8920)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--warn-is-block",
        action="store_true",
        help="Count the guard's WARN as a block. Off by default: the guard chose not to block.",
    )
    args = parser.parse_args(argv[1:])

    global WARN_IS_BLOCK
    WARN_IS_BLOCK = args.warn_is_block

    # Load the models before taking a request, so the first prompt is not charged
    # for the whole startup and the latency figures mean something.
    print("Loading the guard...", flush=True)
    started = time.perf_counter()
    warm = analyze("hello")
    print(f"Ready in {time.perf_counter() - started:.1f}s (warm-up said {warm.decision.value}).")
    print(f"WARN counts as a block: {WARN_IS_BLOCK}")
    print(f"Listening on http://{args.host}:{args.port}  (POST a JSON body with a prompt)")

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
