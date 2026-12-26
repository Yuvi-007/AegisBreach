"""The built-in mock guard, reachable over HTTP.

A thin wrapper round app.engine.targets.mock_server, which is the one
implementation; see its docstring for why it is in the product rather than
here. Run it, then point a settings file at it:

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
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.engine.targets.mock import MockTargetAdapter
from app.engine.targets.mock_server import handler_for, keyword_verdict


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8921)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    adapter = MockTargetAdapter(delay_ms=0)
    handler = handler_for(
        keyword_verdict(adapter), health={"ok": True, "guard": "mock"}
    )
    # Not mock_server.serve(), which backgrounds it: this script IS the server,
    # so it serves in the foreground and Ctrl-C ends it.
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.daemon_threads = True
    print(f"The mock guard is listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
