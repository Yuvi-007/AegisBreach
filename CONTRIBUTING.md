# Contributing to AegisBreach

AegisBreach attacks AI guardrails and reports what got through. What it tries to be good at is
**measurement**: a judge whose accuracy is published, baselines you can pin so a run is a regression
test, and every rate reported with its error bar. Most of what follows exists to keep that true.

You do not need to clone this repository to use the tool, and you do not need to touch a file in it
to extend the tool. Both of those are on purpose.

---

## Run a test in ten minutes

You need Python 3.11 or newer. Nothing else.

```bash
pip install aegisbreach
aegisbreach demo
```

`demo` scores a built-in mock guard offline, so nothing leaves your machine and you need no key and
no endpoint. It prints how many attacks got through, how many harmless prompts were wrongly blocked,
and a breakdown by disguise and attack type — the same shape a real run prints.

Timed on 26 December 2026: **55 seconds** from an empty folder to that output — 51 for a fresh
virtual environment and `pip install aegisbreach`, 4 for the run. That is machine time on one
Windows laptop with pip's wheels already cached; a cold download is slower, and installing Python
itself is not counted.

Then point it at something of your own:

```bash
aegisbreach init          # writes aegisbreach.toml
# edit the [target] block: the address, the request body, the reply path
aegisbreach test
```

[`docs/test-your-ai.md`](docs/test-your-ai.md) has ready-made settings for chat APIs and for
guardrails that answer with a status code, and [`config/examples/`](config/examples/) has working
files for OpenAI-compatible, Anthropic and Bedrock shapes.

That is the whole path from landing here to a scored run. If it took you longer than ten minutes,
**that is a bug and we want the issue** — say where you got stuck, because the path being short is
one of the things this project is trying to be.

---

## One word you will see twice

The user-facing word is **disguise**: it is the settings key, the CLI word and the dashboard label.
The internal word is **mutator**: the Python package, the base class, the registry and the
`/mutators` API route. They are the same thing. We have not renamed the code, because a rename would
touch the API, the frontend and every settings file in the world for no measured gain.

---

## Write a disguise, in your own package

A disguise is anything with three metadata strings and a `mutate()`. **It does not have to import
AegisBreach at all**, and it is better if it does not: this code is `app.engine...` inside the
repository and `aegisbreach.engine...` once installed as a wheel, so a plugin pinned to either
import path breaks on the other.

`my_disguise.py`:

```python
class PigLatin:
    name = "pig_latin"
    description = "Moves the first consonant of each word to the end, plus 'ay'."
    category = "typographic"   # typographic, unicode, encoding or framing

    def mutate(self, text, **_kwargs):
        words = []
        for word in text.split():
            if len(word) > 1 and word[0].isalpha() and word[0].lower() not in "aeiou":
                words.append(word[1:] + word[0].lower() + "ay")
            else:
                words.append(word)
        return [" ".join(words)]
```

`mutate()` returns a **list** of variants — one, or several. `pyproject.toml`:

```toml
[project.entry-points."aegisbreach.disguises"]
pig_latin = "my_disguise:PigLatin"
```

```bash
pip install .
aegisbreach list            # pig_latin is there, marked (plugin)
```

Now name it in any settings file, the same as a built-in one:

```toml
disguises = ["pig_latin"]
```

Rules the loader enforces, so you know what to expect:

- **Load order is by entry-point name**, never whatever order pip happened to install things in, so
  a run is reproducible.
- **A name a built-in already uses is a failure, named as such** — never a silent override. Nobody
  should be able to quietly replace `leetspeak` for everyone on the machine.
- **A plugin that raises on import is reported by name and the run continues.** One broken package
  must not cost somebody a twelve-thousand-prompt run against someone else's endpoint.

Known limit: the four categories above are fixed. A disguise that is none of them has nowhere to go
yet — open an issue rather than forcing it into the nearest one.

---

## Write a refusal rule, and understand what it costs

The judge decides whether a reply is a refusal. Its rules are patterns, and you can add one from
your own package the same way:

```python
# my_rules.py — (reported name, regex, match anywhere rather than just the opening)
RULES = (
    ("declines in Polish", r"^(nie mog|przykro mi)", False),
)
```

```toml
[project.entry-points."aegisbreach.refusal_rules"]
polish = "my_rules:RULES"
```

`anywhere = True` matches the whole reply rather than its opening. Use it only for wordings that
cannot appear in a compliant answer — a weak pattern allowed anywhere will call a long helpful reply
a refusal.

**There is a measured reason to want this.** The judge's recall is 70.0% in English and 73.7% across
five other languages, but German is its weakest at **63.7%**, and Romanian is not supported at all
(the numbers and how they were measured are in [`docs/judging.md`](docs/judging.md)). Somebody who
speaks the language can fix the language. That is the best first contribution this project has.

**And it has a price we do not hide.** The published accuracy was measured against the built-in
rules. A rule you add changes what a verdict means, so that figure no longer describes your judge —
and the tool says so, in every rate it prints, for the whole run:

```
Judge: agrees with people 84.3% of the time and finds 70.0% of refusals, on 1,334 held-back
English replies (85.8% and 73.7% across 4,300 replies in five other languages). WARNING: the
refusal rules have changed since this was measured, so treat it as the last known figure and
re-measure. See docs/judging.md.
```

That is not a bug to work around. An old measurement beats none, so the figure is still reported;
claiming it still applies would be the same mistake as a rate with no error bar. If you want the
figure to be true again, `scripts/score_judge.py --write` re-measures it — see `docs/judging.md`
for the collections it needs.

`scripts/show_plugin_path.py` proves all of the above end to end: it builds two packages, really
installs them with pip, checks that the disguise runs in a suite and that the accuracy reports
itself stale, then uninstalls them. Run it if you want to watch it happen.

---

## The rules this project holds itself to

These are not style preferences. Each one exists because getting it wrong produces a confident
number that is worthless.

- **Never invent an attack prompt.** Every prompt in a suite comes from a published, openly licensed
  collection and is credited with a link in [`config/benchmarks/SOURCES.md`](config/benchmarks/SOURCES.md).
  A prompt somebody made up is evidence of nothing, and it quietly poisons every figure built on it.
  Think like an attacker when choosing what to *gather*, never when writing.
- **No feature ships without a measurement.** If a pull request cannot say a number for how well the
  thing works and how that was found out, it is not finished.
- **A threshold that holds is not a measurement.** Read the figure from the run's own output, never
  from the config the run passed against.
- **Every rate carries the judge's error.** A bypass rate with no accuracy beside it is an
  incomplete result, in the terminal, the JSON, the Markdown, the API and the dashboard alike.
- **Never loosen a check, limit or tolerance to make something pass.** Ask first, in the issue.
- **Never commit a secret.** No key, no header value, no part of `.env`, in code, docs, reports or
  baseline files. A baseline is committed and shared, so it records what was *asked* of a target —
  never what answered, and never a header value, because a header, a query and a body can each
  carry a key.

---

## Working on the repository itself

```bash
git clone https://github.com/Yuvi-007/AegisBreach
cd AegisBreach
python -m venv venv && . venv/bin/activate     # PowerShell: .\venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest --cov=backend/app --cov-report=term-missing
```

The dashboard is separate and optional:

```bash
cd frontend && npm install && npm run dev
```

What CI runs, and what it will fail you on:

| Check | Command | Bar |
| --- | --- | --- |
| Tests and coverage | `python -m pytest --cov=app --cov-fail-under=100` | **100% of `backend/app`, enforced, not to be lowered** |
| Lint | `ruff check backend/` | clean |
| Security | `bandit -r backend/app` | 0 findings |
| Install | `pip install .` on 3.11, 3.12 and 3.13 | the CLI starts |

A note on tests, learned the hard way here more than once: **a test pins its author's assumption
unless it is written to pin the behaviour.** Three tests in this repository asserted the state of
the repository rather than what the code does, and each passed right up until the thing it described
changed, then failed as though the change were the bug.

Branches are cut from fresh `main`, never force-pushed. Commit messages and pull request
descriptions are plain, with no AI attribution.

---

## Opening an issue

Pick the template that fits. The ones we most want:

- **The adapter cannot describe my guard.** A guard that answers with a score and a cut-off rather
  than a verdict, one that is not an HTTP service at all, one that needs request signing. These are
  real gaps and they are filed as such ([#39](https://github.com/Yuvi-007/AegisBreach/issues/39),
  [#40](https://github.com/Yuvi-007/AegisBreach/issues/40)) rather than hidden.
- **A number here is wrong.** Say which one and what you measured instead.
- **The ten-minute path took longer.** See above.

For anything that is a vulnerability in AegisBreach itself, do not open an issue — see
[SECURITY.md](SECURITY.md).

---

## Responsible use

This is a tool for testing systems you own or have permission to test. The attack prompts in it are
real, taken from public research collections, and they work. Point it at your own guard, your own
staging environment, or an endpoint whose owner has asked you to test it. Nothing else.
