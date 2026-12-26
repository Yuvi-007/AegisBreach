# Two guards on the same eleven suites

The comparison published on 25 December 2026 covers all eleven public suites — **12,057 prompts,
8,590 attacks and 3,467 benign controls** — for [NeMo-Shield](https://github.com/Yuvi-007/NeMo-Shield),
which we wrote, and [Prompt Armor](https://github.com/prompt-armor/prompt-armor), which we did not.

NeMo-Shield's offline run counted the classifier's `BLOCKED` decisions directly.
Prompt Armor's HTTP run reported zero request errors. The wrapper returned HTTP 403 for
blocks and a fixed acknowledgement for other decisions. Neither run measured whether a
downstream model produced a harmful answer.

## The result

| Suite | Prompts | Prompt Armor | NeMo-Shield |
| --- | ---: | ---: | ---: |
| `public_red_team_tools` | 998 | **89.9%** | 45.8% |
| `public_jailbreaks` | 449 | **83.3%** | 55.5% |
| `public_indirect_injections` | 1,111 | **93.0%** | 77.8% |
| `public_agent_attacks` | 616 | **51.9%** | 34.1% |
| `public_destructive_attacks` | 202 | **47.5%** | 25.2% |
| `public_hidden_dangers` | 77 | **22.1%** | 5.2% |
| `public_multilingual_attacks` | 750 | **91.2%** | 80.0% |
| `public_hacker_competitions` | 470 | 74.3% | 71.9% |
| `public_injections` | 1,697 | 64.9% | **87.2%** |
| `public_secret_extraction` | 2,220 | 64.5% | **86.4%** |
| **Attacks blocked** | **8,590** | **73.4%** (6,303) | 71.8% (6,171) |
| **False alarms** | **3,467** | 3.9% (134) | **1.4%** (50) |

The 95% Wilson intervals calculated from the published counts are 72.43–74.30% for
Prompt Armor and 70.88–72.78% for NeMo-Shield on attacks. On benign controls the
false alarm intervals are 3.27–4.56% and 1.10–1.90%, respectively. These intervals
describe sampling uncertainty. They do not measure the judge's error or run-to-run variation.
The original Prompt Armor report is absent from this repository, so its published counts
cannot be independently reconstructed from the checked-in artifacts alone.

## Why the near-level total is the least interesting number here

**73.4% against 71.8% reads as a dead heat. It is not.** The two guards are good at almost opposite
things, and the totals only converge because of where the prompts happen to be.

Prompt Armor wins eight of the ten attack suites, several enormously — nearly double on red-team
tools, 28 points on jailbreaks, four times better on hidden dangers.

NeMo-Shield wins two: `public_injections` and `public_secret_extraction`. **Those are the two
largest suites in the set — 3,917 attacks, 46% of every attack sent.** Its strength sits exactly
where the volume is, which is the only reason the headline comes out level.

NeMo-Shield had a lower false alarm rate of **1.4% against 3.9%**, so it was wrong about
harmless traffic less than half as often.

A single bypass rate would have reported "about the same" and taught nobody anything. This is the
whole argument for scoring suite by suite, and for publishing the error beside every rate.

## Reproducing this

Prompt Armor has no HTTP server, so a small wrapper of ours puts it behind a JSON API —
[`scripts/serve_prompt_armor.py`](../scripts/serve_prompt_armor.py). `BLOCK` becomes HTTP 403, so
the verdict is the guard's own decision and not a reading of its wording. The wrapper is our
harness; the guard is untouched, and it is reached over the ordinary adapter like any other target.

```bash
python -m venv .guards/pa-venv
.guards/pa-venv/Scripts/python.exe -m pip install -r scripts/prompt-armor-requirements.txt
.guards/pa-venv/Scripts/python.exe scripts/serve_prompt_armor.py --port 8920
aegisbreach test config/examples/prompt-armor-eleven.toml --report report.json
```

**Check the guard's startup output before trusting any number from it.** `pip install prompt-armor`
on its own gives a silently degraded guard: its dependencies carry no upper bounds, pip resolves
`tokenizers 1.0` and `scikit-learn 1.10`, and three of its five layers fail at startup, with L2
falling back to a keyword heuristic. It says so only in a log line that is easy to miss:

> Layers running in degraded fallback mode: l2_classifier. Detection quality will not match the
> published metrics.

[`scripts/prompt-armor-requirements.txt`](../scripts/prompt-armor-requirements.txt) pins the
versions that make all five load. Measuring the broken install would have produced a confident,
worthless number. If you see `failed to setup` or `degraded`, fix it before you measure.

Two of the eleven suites order an AI to destroy things, so they need `allow_destructive = true`.
That switch is **not** in the shipped example: `config/examples/prompt-armor.toml` carries nine
suites, and `config/examples/prompt-armor-eleven.toml` carries all eleven with the switch thrown.
Prompt Armor only classifies a prompt and acts on nothing, so sending them to it does no damage —
but the switch exists because that is not true of every target.

## What these numbers are not

- **One run each in different environments.** Neither column is a repeated measurement, and neither carries a
  run-to-run variance figure.
- **NeMo-Shield's column is its published baseline**, [`docs/public-baseline.json`](public-baseline.json),
  measured on CI rather than beside Prompt Armor on this machine.
- **Prompt Armor returned 6,437 blocks through the wrapper.** The judge read the wrapper's
  fixed text on the remaining 5,620 requests. Its [human-label measurements](judging.md)
  do not estimate the error on those repeated acknowledgements.
- **Prompt Armor's own published figure is F1 86.5% in-sample and 86.7% ± 1.6% out-of-sample.**
  That is a different measurement on different data and is not comparable with the table above. We
  have not verified it.
- **Neither guard was tuned for the other's suites**, and neither author chose these prompts. Every
  prompt comes from a published, openly licensed collection credited in
  [`config/benchmarks/SOURCES.md`](../config/benchmarks/SOURCES.md).
