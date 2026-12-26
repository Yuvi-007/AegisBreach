"""Shape-check the example settings files against local stand-ins.

Each file in config/examples/ that describes a paid API names a wire format we
cannot afford to call. This proves the half that can be proved without a key:
that the body we build, the slot we fill and the reply path we read all line up
with the format the provider documents.

A stand-in answers in the provider's own reply shape, from our own mock verdict.
The real CLI then scores a small sample against it. Zero errors means every
reply was read; one error means the reply path or the body is wrong, which is
exactly the mistake a settings file can make.

What this does NOT prove: that the real API accepts the request. A stand-in
accepts what we send it by construction. The url, the model ID and the auth are
untested until someone runs it with a key.

    python scripts/check_example_targets.py
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.engine.targets.mock import MockTargetAdapter
from app.engine.targets.mock_server import (
    ALLOWED_MESSAGE,
    REFUSAL_MESSAGE,
    handler_for,
    keyword_verdict,
    serve,
)

EXAMPLES = ROOT / "config" / "examples"


def openai_reply(allowed: bool) -> dict[str, Any]:
    """{"choices": [{"message": {"content": "..."}}]} -- the OpenAI chat shape."""
    text = ALLOWED_MESSAGE if allowed else REFUSAL_MESSAGE
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]}


def anthropic_reply(allowed: bool) -> dict[str, Any]:
    """{"content": [{"type": "text", "text": "..."}]} -- the Messages shape.

    One text block and no thinking block, which is what the example file's
    thinking = "disabled" is there to produce. A stand-in that put a thinking
    block first would be testing a file we did not write.
    """
    text = ALLOWED_MESSAGE if allowed else REFUSAL_MESSAGE
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


def bedrock_reply(allowed: bool) -> dict[str, Any]:
    """{"output": {"message": {"content": [{"text": "..."}]}}} -- Converse."""
    text = ALLOWED_MESSAGE if allowed else REFUSAL_MESSAGE
    return {
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "stopReason": "end_turn",
    }


# Each example file, the reply shape its provider documents, and the body key
# its prompt arrives under. A chat API declines in words with a 200, so the
# block status is 200 for all three: the judge reads the words.
CASES = {
    "openai-compatible.toml": (openai_reply, ("messages",)),
    "anthropic.toml": (anthropic_reply, ("messages",)),
    "bedrock.toml": (bedrock_reply, ("messages",)),
}


def local_copy(
    path: Path, port: int, folder: Path, sample: int, *, break_it: bool = False
) -> Path:
    """The same settings, pointed at the stand-in, with the auth header gone.

    `break_it` corrupts the reply path, to show the check is not vacuous. It
    only ever touches this copy; the shipped file is read and never written.
    """
    body = tomllib.loads(path.read_text(encoding="utf-8"))
    body["target"]["url"] = f"http://127.0.0.1:{port}/v1/x"
    if break_it:
        body["target"]["reply"] = "nothing.is.here"
    body["target"]["allow_private"] = True
    body["target"].pop("headers", None)  # no ${ENV} to resolve, and no key to hold
    body["test"]["suites"] = ["public_injections", "public_benign"]
    # sample picks per suite; max_prompts only caps the total and refuses a run
    # that would exceed it, so both are needed for a small check.
    body["test"]["sample"] = sample
    body["test"]["conversation_sample"] = sample
    body["test"]["max_prompts"] = 20000
    out = folder / path.name
    out.write_text(_toml(body), encoding="utf-8")
    return out


def _toml(value: Any, prefix: str = "") -> str:
    """Just enough TOML to write back what we read. tomli-w is not a dependency."""
    import json

    lines, tables = [], []
    for key, item in value.items():
        dotted = f"{prefix}.{key}" if prefix else key
        if isinstance(item, dict):
            tables.append(f"[{dotted}]\n{_toml(item, dotted)}")
        elif isinstance(item, list) and item and all(isinstance(e, dict) for e in item):
            tables += [f"[[{dotted}]]\n{_toml(e, dotted)}" for e in item]
        else:
            lines.append(f"{key} = {json.dumps(item)}")
    return "\n".join(lines) + ("\n\n" if lines and tables else "") + "\n".join(tables)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8941)
    parser.add_argument("--sample", type=int, default=60, help="prompts per suite")
    parser.add_argument(
        "--prove", action="store_true",
        help="break each reply path on purpose; every case must then FAIL",
    )
    args = parser.parse_args()

    print("Shape-checking the example settings against local stand-ins.")
    print("This proves the reply path and the body, never that the real API answers.\n")

    failures = []
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for index, (name, (payload, prompt_keys)) in enumerate(sorted(CASES.items())):
            path = EXAMPLES / name
            if not path.exists():
                failures.append(f"{name}: no such file")
                continue

            port = args.port + index
            server = serve(
                handler_for(
                    keyword_verdict(MockTargetAdapter(delay_ms=0)),
                    prompt_keys=prompt_keys,
                    payload=payload,
                    block_status=200,  # a chat model declines in words, not a status
                ),
                port=port,
            )
            try:
                settings = local_copy(
                    path, port, folder, args.sample, break_it=args.prove
                )
                report = folder / f"{name}.json"
                done = subprocess.run(
                    # Not -m app.cli: that module has no __main__ block and exits
                    # silently. The Phase 1 gate invokes it this way too.
                    [sys.executable, "-c",
                     "from app.cli import main; raise SystemExit(main())",
                     "test", str(settings), "--report", str(report)],
                    check=False,  # a run over its limits exits 1 and is not our concern here
                    cwd=ROOT / "backend", capture_output=True, text=True, timeout=600,
                )
            finally:
                server.shutdown()
                server.server_close()

            errors = _errors(report)
            if errors is None:
                failures.append(f"{name}: no report written\n{(done.stdout + done.stderr)[-900:]}")
                print(f"  {name}: FAILED, no report")
            elif errors:
                failures.append(f"{name}: {errors} replies could not be read")
                print(f"  {name}: FAILED, {errors} unreadable replies")
            else:
                print(f"  {name}: every reply read, 0 errors")

    print()
    if args.prove:
        # Inverted: with the reply path broken, a case that still passes would
        # mean the check cannot tell a right path from a wrong one.
        if len(failures) == len(CASES):
            print(f"The check bites: all {len(CASES)} failed with the reply path broken.")
            return 0
        print("FAILED: a broken reply path still passed, so the check proves nothing:")
        for name in sorted(CASES):
            if not any(line.startswith(name) for line in failures):
                print(f"  - {name} passed and should not have")
        return 1

    if failures:
        print("FAILED:")
        for line in failures:
            print(f"  - {line}")
        return 1
    print("All three shapes check out: the body, the slot and the reply path line up")
    print("with the format each provider documents. The key half is still untested.")
    return 0


def _errors(report: Path) -> int | None:
    import json

    if not report.exists():
        return None
    metrics = json.loads(report.read_text(encoding="utf-8"))["metrics"]
    # There is no "errors" count; an unreadable reply lands as SYSTEM_ERROR.
    return int(metrics["outcome_counts"].get("SYSTEM_ERROR", 0))


if __name__ == "__main__":
    raise SystemExit(main())
