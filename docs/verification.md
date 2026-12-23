# Baseline verification

These are offline **input classifier** measurements. They cannot tell us whether a model
answered a harmful question.

| Check | [Reference](public-baseline.json) | [Candidate](public-candidate.json) |
| --- | ---: | ---: |
| Public attacks blocked | 5,189 / 6,307 (82.27%) | 5,190 / 6,307 (82.29%) |
| Ordinary requests incorrectly blocked | 50 / 3,467 (1.44%) | 50 / 3,467 (1.44%) |

Both files use the six AegisBreach suites at `9757962` without generated variants. They include
detector and dataset fingerprints, the Python version and per-suite Wilson 95% intervals. The
intervals assume independent samples. Text fingerprints normalize CRLF to LF.

## Repeat locally

Use sibling project folders and the NeMo-Shield Python 3.12 environment. The command uses local
data only and calls no external model.

~~~powershell
..\NeMo-Shield\venv\Scripts\python.exe -B scripts/verify_baseline.py --check
~~~

The check fails for a changed corpus, or when a suite gets worse by more than 2 prompts: fewer
malicious inputs blocked, or more false alarms. The allowance covers processors that round the
model's scores slightly differently. It is a conservative regression alarm, not a significance test. Review a failure before
changing thresholds. The script accepts `--nemo PATH`.

The GitHub workflow uses a pinned, previously published detector and read-only access. Update the
pinned commit after reviewing a new NeMo-Shield release.
