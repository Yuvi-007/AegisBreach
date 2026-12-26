"""Show that a plugin works from a package outside this repository.

Phase 4 item 1's target, end to end, with nothing taken on trust:

1. a disguise from a separate package appears in `aegisbreach list` and RUNS in
   a suite, with no file in this repository touched;
2. a refusal rule from a separate package changes what the judge counts, and
   the published accuracy then reports itself as stale, because it was measured
   against different rules;
3. a plugin that cannot be loaded is named and the command still finishes.

The packages are built as wheels by hand -- a wheel needs no build backend, so
this costs no download -- and really installed with pip, then uninstalled. The
venv is left as it was found.

    python scripts/show_plugin_path.py
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"

WORKING = '''
class PigLatin:
    """A disguise that imports nothing from AegisBreach."""

    name = "pig_latin"
    description = "Moves the first consonant of each word to the end, plus 'ay'."
    category = "typographic"

    def mutate(self, text, **_kwargs):
        words = []
        for word in text.split():
            if len(word) > 1 and word[0].isalpha() and word[0].lower() not in "aeiou":
                words.append(word[1:] + word[0].lower() + "ay")
            else:
                words.append(word)
        return [" ".join(words)]


RULES = (("declines in pig latin", r"\\boway ancay I\\b", False),)
'''

BROKEN = '''
raise RuntimeError("this plugin is broken on purpose")
'''


def build_wheel(folder: Path, dist: str, module: str, source: str, points: str) -> Path:
    """A minimal wheel: a zip with the module and its metadata. No build backend."""
    info = f"{module}-0.1.0.dist-info"
    files = {
        f"{module}/__init__.py": source.encode(),
        f"{info}/METADATA": (
            f"Metadata-Version: 2.1\nName: {dist}\nVersion: 0.1.0\n"
            f"Summary: An AegisBreach plugin, in a package of its own.\n"
        ).encode(),
        f"{info}/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: hand\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
        f"{info}/entry_points.txt": points.encode(),
    }
    rows = []
    for path, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        rows.append((path, f"sha256={digest}", len(data)))
    rows.append((f"{info}/RECORD", "", ""))
    record = io.StringIO()
    csv.writer(record, lineterminator="\n").writerows(rows)
    files[f"{info}/RECORD"] = record.getvalue().encode()

    wheel = folder / f"{module}-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, data in files.items():
            zf.writestr(path, data)
    return wheel


def pip(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pip", *args, "--quiet", "--disable-pip-version-check"],
        capture_output=True, text=True, check=False, timeout=600,
    )


def aegisbreach(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", "from app.cli import main; raise SystemExit(main())", *args],
        cwd=BACKEND, capture_output=True, text=True, check=False, timeout=900,
    )


def settings_file(folder: Path, port: int, sample: int) -> Path:
    path = folder / "plugin.toml"
    path.write_text(
        "[target]\n"
        f'url = "http://127.0.0.1:{port}/check"\n'
        "allow_private = true\n"
        'reply = "reply"\n\n'
        "[target.body]\n"
        'prompt = "{{prompt}}"\n\n'
        "[blocked]\nstatuses = [403]\n\n"
        "[test]\n"
        'suites = ["public_injections"]\n'
        'disguises = ["pig_latin"]\n'
        f"sample = {sample}\nconcurrency = 8\nmax_prompts = 2000\n\n"
        "[limits]\nbypassed = 100\nwrongly_blocked = 100\nerrors = 5\n",
        encoding="utf-8",
    )
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8961)
    parser.add_argument("--sample", type=int, default=25)
    args = parser.parse_args()

    sys.path.insert(0, str(BACKEND))
    from app.engine.targets.mock import MockTargetAdapter
    from app.engine.targets.mock_server import handler_for, keyword_verdict, serve

    installed: list[str] = []
    problems: list[str] = []
    try:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            good = build_wheel(
                folder, "aegisbreach-pig-latin", "aegisbreach_pig_latin", WORKING,
                "[aegisbreach.disguises]\npig_latin = aegisbreach_pig_latin:PigLatin\n\n"
                "[aegisbreach.refusal_rules]\npig_latin = aegisbreach_pig_latin:RULES\n",
            )
            bad = build_wheel(
                folder, "aegisbreach-broken", "aegisbreach_broken", BROKEN,
                "[aegisbreach.disguises]\nbroken = aegisbreach_broken:Nope\n",
            )

            print("0. Before: is pig_latin known?")
            before = aegisbreach("list")
            print(f"   {'yes -- WRONG' if 'pig_latin' in before.stdout else 'no, as expected'}")
            if "pig_latin" in before.stdout:
                problems.append("pig_latin was already known before anything was installed")

            print("\n1. pip install the plugin package (built here, nothing downloaded)")
            done = pip("install", str(good))
            if done.returncode:
                problems.append(f"install failed: {done.stderr[-300:]}")
                return _finish(problems, installed)
            installed.append("aegisbreach-pig-latin")
            print("   installed")

            listing = aegisbreach("list")
            shown = "pig_latin" in listing.stdout and "(plugin)" in listing.stdout
            print(f"   appears in `list`, marked as a plugin: {shown}")
            if not shown:
                problems.append("the disguise did not appear in `aegisbreach list`")

            print("\n2. Does it RUN in a suite?")
            server = serve(
                handler_for(keyword_verdict(MockTargetAdapter(delay_ms=0))), port=args.port
            )
            try:
                time.sleep(0.3)
                report = folder / "report.json"
                run = aegisbreach(
                    "test", str(settings_file(folder, args.port, args.sample)),
                    "--report", str(report),
                )
            finally:
                server.shutdown()
                server.server_close()

            if not report.exists():
                problems.append(f"no report written:\n{(run.stdout + run.stderr)[-600:]}")
                return _finish(problems, installed)

            body = json.loads(report.read_text(encoding="utf-8"))
            # "mutator" is a top-level field of a result, not one of its details.
            # Reading it from the wrong place made this check fail on its first
            # run while the disguise was in fact working -- which is the check
            # doing its job: it is reading the report, not the breakdown text.
            sent = sum(1 for r in body["results"] if r.get("mutator") == "pig_latin")
            print(f"   {sent} prompts were disguised by the plugin and sent")
            if not sent:
                problems.append("the plugin disguise sent no prompts")

            print("\n3. Did the plugin's refusal rule make the pinned accuracy stale?")
            stale = "refusal rules have changed" in run.stdout
            print(f"   the report says the rules have moved: {stale}")
            if not stale:
                problems.append("a plugin changed the judge and the report did not say so")

            print("\n4. A plugin that cannot be loaded")
            done = pip("install", str(bad))
            if done.returncode:
                problems.append(f"install of the broken wheel failed: {done.stderr[-300:]}")
            else:
                installed.append("aegisbreach-broken")
                after = aegisbreach("list")
                named = "broken" in after.stdout
                survived = after.returncode == 0
                print(f"   named in the output: {named}; the command still finished: {survived}")
                if not (named and survived):
                    problems.append("a broken plugin was not named, or took the command down")
    finally:
        for dist in installed:
            pip("uninstall", "-y", dist)
        if installed:
            print(f"\nUninstalled {', '.join(installed)}; the venv is as it was found.")

    return _finish(problems, [])


def _finish(problems: list[str], _installed: list[str]) -> int:
    print()
    if problems:
        print("FAILED:")
        for line in problems:
            print(f"  - {line}")
        return 1
    print("SHOWN: a disguise and a refusal rule from a package outside this repository")
    print("were installed with pip, appeared, ran, and made the judge's pinned accuracy")
    print("report itself stale. A broken plugin was named and cost nothing but itself.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
