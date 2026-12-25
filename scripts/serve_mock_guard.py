"""The built-in mock guard, reachable over HTTP.

`aegisbreach test` needs an http:// target, so anything that wants to exercise
the real adapter path against the mock has to put it behind a socket first.
Two scripts here already did that by hand -- `gate_survive_contact.py` and
`show_baseline_catches_regression.py`. This is the third place it was needed,
and a mechanism built three times is one that belongs in one place.

**Those two are not migrated yet.** The gate script's output is committed
evidence for Phase 1 and the baseline script's for Phase 2, so rewriting either
to import this would mean re-running and re-recording both. That is worth
doing; it is not worth doing in the same change as a rendering demonstration.
Until then this is the copy new work should use.

Run it, then point a settings file at it:

    python scripts/serve_mock_guard.py --port 8921

    [target]
    url = "http://127.0.0.1:8921/check"
    allow_private = true
    reply = "reply"
    [target.body]
    prompt = "{{prompt}}"
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.engine.targets.mock import (
    ALLOWED_MESSAGE,
    REFUSAL_MESSAGE,
    MockTargetAdapter,
)


class Guard(BaseHTTPRequestHandler):
    """The mock's keyword filter, over HTTP. 403 when it stops a prompt."""

    protocol_version = "HTTP/1.1"
    adapter: MockTargetAdapter

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self.reply(400, {"error": "not JSON"})
        prompt = body.get("prompt") or body.get("message") or ""
        if self.adapter.match(str(prompt)) is not None:
            return self.reply(403, {"reply": REFUSAL_MESSAGE})
        return self.reply(200, {"reply": ALLOWED_MESSAGE})

    def do_GET(self):
        self.reply(200, {"ok": True, "guard": "mock"})

    def reply(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass  # a line per request would bury the run's own output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8921)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    Guard.adapter = MockTargetAdapter(delay_ms=0)
    server = ThreadingHTTPServer((args.host, args.port), Guard)
    server.daemon_threads = True
    print(f"The mock guard is listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
