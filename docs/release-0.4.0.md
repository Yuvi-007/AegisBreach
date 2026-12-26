# AegisBreach 0.4.0

The CLI package and GitHub Action use v0.4.0. The dashboard API retains its independent version.

## What to review

| Area | Evidence | Remaining limit |
| --- | --- | --- |
| Baseline integrity | [Verification](verification.md) covers two classifier revisions, 11 suites and 12,057 cases per revision. | Matching totals cannot identify a deployed model. |
| Recovery | The interrupted loopback run reproduced all 11,778 results after one resume. Timing and retry counts are excluded from equality. | Keep the original installation to finish an old checkpoint. |
| Live delivery | [500 benign questions](verification.md#phase-4-deployed-gateway-check) arrived in order without errors. | One repeated arithmetic pattern and a mock language model cannot establish general accuracy. |
| Compatibility | [Local classifiers](verification.md#using-an-installed-local-classifier) accept strings or text blocks. | [Issue #51](https://github.com/Yuvi-007/AegisBreach/issues/51) remains open for HTTP conversations. |

The measurements above come from the working tree during development.
They are separate from the installation checks on the release artifacts.
See the [changelog](../CHANGELOG.md) and [upgrade guide](test-your-ai.md#upgrading-to-040).
