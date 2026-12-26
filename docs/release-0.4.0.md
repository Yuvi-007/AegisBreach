# AegisBreach 0.4.0 review

**Unreleased.** The CLI package version is 0.4.0. The dashboard API retains
its independent version. The published Action and the separate demo repository
remain on v0.3.0 until a new release is available.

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

## Release checks

- Review the changes, including new files, before creating a release commit.
- Confirm CI on the reviewed revision and check both offline classifier jobs.
  Run the release workflow manually to validate the distributions without publishing.
- Before tagging, date the changelog and remove the review notice. Rebuild
  and verify the final artifacts after any edits. The version tag must match
  the package metadata. A matching tag push starts publication.
- After publication, verify the package independently, update the Action
  examples and demo pin, then confirm the demo workflow on its own repository.
  Close issues individually against the verified fixes. A maintainer-owned
  demo does not count as independent adoption.
