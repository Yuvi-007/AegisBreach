"""Run the normal CLI against a pinned input classifier, entirely in process.

The real classifier supplies each decision.
No prompts are forwarded to a service or generative model.
"""
import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import cli


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detector", type=Path)
    parser.add_argument("--revision", choices=["reference", "candidate"], default="reference")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    detector = args.detector.resolve()
    manifest = json.loads((ROOT / "docs/classifier-revisions.json").read_bytes())[args.revision]
    for name, expected in manifest["files"].items():
        data = (detector / name).read_bytes()
        if not name.endswith(".onnx"):
            data = data.replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise SystemExit(f"Classifier source changed: {name}")
    sys.path.insert(0, str(detector))
    from backend.security import canonicalize_text

    spec = importlib.util.spec_from_file_location("actions", detector / "config/actions.py")
    actions = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(actions)

    async def classify(prompt):
        decision = await actions.classify_threat(canonicalize_text(prompt))
        return {"action": decision["rail_action"]}

    settings = str(ROOT / "config/offline-classifier.toml")
    command = (["baseline", "save", settings, "--out", str(args.out)] if args.out else
               ["test", settings, "--baseline", str(args.baseline)])
    print(f"Offline classifier {manifest['commit']}", flush=True)
    return cli.main(command, classifier=classify)


if __name__ == "__main__":
    raise SystemExit(main())
