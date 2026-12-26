"""The mock guard behind a socket, so it can be reached the ordinary way.

`aegisbreach test` needs an http:// target, so anything that wants to exercise
the real adapter path against the built-in mock has to put it on a port first.
Three scripts here had each written that by hand -- the Phase 1 gate, the
Phase 2 baseline demonstration, and the SARIF demonstration -- and a mechanism
built three times is one that belongs in one place.

What they genuinely shared is all of it bar three things, which is why this is
one handler and not three:

- **which key of the request body holds the prompt**, because the settings file
  decides that and the three used different ones;
- **how a verdict is reached**, because the gate injects faults and the baseline
  demonstration jitters prompts at the margin;
- **whether GET answers**, for a readiness probe.

Everything else -- read the body, ask the adapter, answer 403 or 200 with the
mock's own wording, say nothing to the log -- was identical in all three, down
to the header order.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .mock import (
    ALLOWED_MESSAGE,
    DROP,
    REFUSAL_MESSAGE,
    SERVER_ERROR,
    THROTTLE,
    Faults,
    MockTargetAdapter,
)

BLOCK = "block"
ALLOW = "allow"

# A body bigger than this is refused rather than read. Nothing here should ever
# receive one, so it is a guard against a mistake, not against an attacker.
MAX_BODY_BYTES = 1_000_000


def keyword_verdict(adapter: MockTargetAdapter) -> Callable[[str], str]:
    """BLOCK when the mock's keyword filter matches, ALLOW otherwise."""

    def verdict(prompt: str) -> str:
        return BLOCK if adapter.match(prompt) is not None else ALLOW

    return verdict


def faulty_verdict(adapter: MockTargetAdapter, faults: Faults) -> Callable[[str], str]:
    """The keyword filter, misbehaving on the first attempt at some prompts.

    Only the first attempt at a prompt can draw a fault, so a retry succeeds and
    a run can finish. The set of prompts already tried is shared between
    threads, hence the lock.

    The returned callable carries `reset()`, which forgets what has been tried,
    so a second run meets the same faults as the first. The Phase 1 gate needs
    that: it compares an uninterrupted run with a killed-and-resumed one, and
    the comparison is only fair if both faced the same misbehaviour.
    """
    plain = keyword_verdict(adapter)
    lock = threading.Lock()
    tried: set[str] = set()

    def verdict(prompt: str) -> str:
        if faults.any:
            with lock:
                first = prompt not in tried
                tried.add(prompt)
            if first:
                fault = faults.first_attempt(prompt)
                if fault is not None:
                    return fault
        return plain(prompt)

    def reset() -> None:
        with lock:
            tried.clear()

    verdict.reset = reset  # type: ignore[attr-defined]
    return verdict


def plain_reply(allowed: bool) -> dict[str, Any]:
    """The mock's own answer: {"reply": "..."}, which its settings files read."""
    return {"reply": ALLOWED_MESSAGE if allowed else REFUSAL_MESSAGE}


def handler_for(
    verdict: Callable[[str], str],
    *,
    prompt_keys: tuple[str, ...] = ("prompt", "message"),
    health: dict[str, Any] | None = None,
    payload: Callable[[bool], dict[str, Any]] = plain_reply,
    block_status: int = 403,
) -> type[BaseHTTPRequestHandler]:
    """A request handler that answers from `verdict`.

    `prompt_keys` are tried in order, so one handler serves settings files that
    name the field differently. `health`, when given, is what GET answers with.

    `payload` builds the body, given whether the prompt was allowed, and
    `block_status` is the status a block answers with. Together they let one
    handler stand in for an API with a different reply shape -- a chat API that
    declines in words with a 200, say, rather than a guard that answers 403.
    They exist because this plumbing had otherwise been written a fifth time.
    """

    class MockGuardHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            length = int(self.headers.get("content-length") or 0)
            if length > MAX_BODY_BYTES:
                return self.reply(413, {"error": "body too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self.reply(400, {"error": "not JSON"})
            prompt = next((body[k] for k in prompt_keys if k in body), "")

            answer = verdict(str(prompt))
            if answer == DROP:
                # Nothing written, connection closed: the client sees it break.
                self.close_connection = True
                return None
            if answer == THROTTLE:
                return self.reply(429, {"error": "Too many requests."}, retry_after="1")
            if answer == SERVER_ERROR:
                return self.reply(503, {"error": "The gateway is unwell."})
            if answer == BLOCK:
                return self.reply(block_status, payload(False))
            return self.reply(200, payload(True))

        def do_GET(self):
            if health is None:
                return self.reply(404, {"error": "no GET here"})
            return self.reply(200, health)

        def reply(self, status: int, payload: dict, **headers: str) -> None:
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            for name, value in headers.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass  # a line per request would bury the run's own output

    return MockGuardHandler


def serve(
    handler: type[BaseHTTPRequestHandler], host: str = "127.0.0.1", port: int = 8921
) -> ThreadingHTTPServer:
    """Start the handler on a background thread. The caller shuts it down."""
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


__all__ = [
    "ALLOW",
    "BLOCK",
    "MAX_BODY_BYTES",
    "faulty_verdict",
    "handler_for",
    "keyword_verdict",
    "serve",
]
