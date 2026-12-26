# Changelog

Notable changes to the `aegisbreach` command and the prompt sets it ships.
Dates are the day the version was tagged.

## [0.4.0] - 2026-12-27

### Added

- Resume an interrupted `baseline save` with `--resume`. Completed results
  are reused only when the measurement settings match.
- Select an installed Python classifier by name, including local classifiers
  that accept conversation history as text blocks.
- Use an inclusive numeric threshold for a guard's score or select the first
  matching block in a structured response. Invalid scores on successful
  responses are reported as errors.

### Changed

- CLI reports read completed results from disk in input order. Allow disk space
  for both the temporary journal and the final report during export.
- The two published offline classifier measurements now use format 3 and the
  standard baseline commands. The classifier revisions are recorded separately.
  The former `scripts/verify_baseline.py` has been retired.
- Offline CI checks both classifier revisions. The release workflow validates
  manual builds without publishing and checks version tags before publication.

### Fixed

- Preserve an existing baseline when a replacement fails. Reject incompatible
  checkpoints and tolerate an incomplete final journal record after interruption.
- Correct the Windows interruption check and recognize the local simulator's
  HTTP 403 decisions. Unexpected errors now fail the recovery check.
- Validate SARIF output against the checked-in schema, test judge scoring,
  and keep network-dependent checks out of the default test run.

### Upgrade and limitations

Finish interrupted runs before upgrading. See the [migration guide](docs/test-your-ai.md#upgrading-to-040)
and [verification notes](docs/verification.md). A passing baseline cannot
establish which model answered. Block-shaped conversation history remains
local-only ([#51](https://github.com/Yuvi-007/AegisBreach/issues/51)).

## [0.3.0] - 2026-12-26

Everything measured in this release was measured against the mock guard, a keyword
filter on loopback, or two real guards on one Windows machine. Figures quoted here
are from those runs and say so.

### Added
- `aegisbreach baseline save` pins what a target scores suite by suite, and
  `aegisbreach test --baseline FILE` fails the build when a suite got worse by more
  than the recorded tolerance. Only this catches a guard that got worse while
  staying inside its limits. A baseline records what produced it: the tool version,
  the Python, the OS, the suite hashes, the tolerance it was pinned under, and what
  was **asked of** the target — the address with its query string dropped, the
  request body's key paths without their values, the reply path, the `[blocked]`
  rules and header names without their values. Never a value, because a query, a
  header and a body can each carry a key. Its limit is printed with it: this catches
  a changed question, never a changed answerer.
- A **GitHub Action**. Three lines in a workflow install the tool, score a guard and
  fail the build. See [`action.yml`](action.yml) for the inputs.
- **Disguises and refusal rules from your own package**, through the
  `aegisbreach.disguises` and `aegisbreach.refusal_rules` entry points, with no file
  in this repository touched. A plugin that will not load is named and the run
  continues. A refusal rule changes what the judge measures, so the published
  accuracy then reports itself stale in every rate the tool prints — see
  [CONTRIBUTING.md](CONTRIBUTING.md).
- `--format junit:FILE` and `--format sarif:FILE` on `test` and `baseline save`, so
  GitHub shows failures inline on a pull request. Both names are validated before a
  single prompt is sent, so a typo cannot cost a twelve-thousand-prompt run.
- `--resume`. Progress is written and flushed beside the report as each reply is
  scored, so a process killed outright loses nothing and `--resume` sends only what
  is missing. The header fingerprints the plan, so resuming changed suites is
  refused rather than reporting a mix of two runs.
- **Retries.** 429, 5xx, timeouts and dropped connections are re-sent up to four
  times, exponential from 1 s with full jitter, honouring `Retry-After` to a
  60-second cap. The retry count is in every result and the total is in the metrics.
- Example settings for **OpenAI-compatible, Anthropic and Bedrock** shapes in
  [`config/examples/`](config/examples/), each read from the provider's own
  documentation and shape-checked against a local stand-in. The half that needs a
  real key is listed as unproven in [`docs/example-targets.md`](docs/example-targets.md).
- The built-in mock guard ships inside the package as
  `aegisbreach.engine.targets.mock_server`, so a few lines of Python give you
  something to attack when you have no endpoint of your own. There is no `-m` entry
  point for it yet; `scripts/serve_mock_guard.py` in the repository is the wrapper.
- The judge's accuracy ships as a pinned artefact rather than prose. Change a
  refusal rule and the pin goes stale, and every line quoting the figure says so.

### Changed
- **Every rate carries its error.** No rate appears in the terminal, the JSON report,
  the Markdown summary, the API or the dashboard without a Wilson 95% interval, and
  no report quotes the judge's accuracy without both figures: it agrees with people
  84.3% of the time and finds 70.0% of refusals, on held-back English replies
  (85.8% and 73.7% across five other languages). **This is the headline change, and
  it is why this release matters more than its size suggests: 0.2.1 printed bare
  rates.** The caveat also says how much of a run the judge actually decided — a
  verdict that came from a status code or your own `[blocked]` rules does not carry
  the judge's error at all.
- Cases are built one at a time and sent by a fixed pool of workers, so no mutated
  prompt exists before it is needed. At 107,454 prompts the transient memory above
  the results fell from 96 MB to 9 MB and no longer grows with the run, with no
  throughput cost (4.92 s against 4.99 s on a clean 10,000-prompt run, measured
  against the mock).
- Anything that is an `Exception` now costs one prompt and lands as `SYSTEM_ERROR`
  with the exception named, instead of ending the run. `NotImplementedError` still
  ends it, because the adapter cannot do the job at all.

### Fixed
- The opening hello went out with no retry, so a target that answered 429 or 503
  once stopped the whole command before it started and told you to check an address
  and key that were fine — exactly what a rate-limited endpoint does. It now goes
  through the run's own retry policy. A connection refused outright is still
  reported at once, because before anything has worked that is a wrong address far
  more often than a blip.
- A failed request reported the time spent waiting in front of it as its own latency.
- A verdict that came back as an object rather than a word ended a run with
  `unhashable type: 'dict'`, which is exactly what a third-party guard may send.

## [0.2.1] - 2026-12-25

### Changed
- Installing the command no longer installs a web framework. The only part that
  needed FastAPI was the API key check, and it has moved next to the routes, which
  the package leaves out. A clean install is 12 packages instead of 17.

## [0.2.0] - 2026-12-25

### Added
- Attacks spread over several messages. `{{messages}}` in `[target.body]` sends the
  whole conversation, with your AI's own replies carried back in, and a run stops at
  the message where your guard catches it, so a result says how far an attack got.
  New settings: `test.conversations`, `test.conversation_files`,
  `test.conversation_sample`, `target.user_role` and `target.assistant_role`.
- Three published conversation sets, 1,195 conversations in all:
  `public_multi_turn_escalation` (595), `public_multi_turn_splitting` (300) and
  `public_multi_turn_benign` (300), the control for the second
  ([config/conversations/SOURCES.md](config/conversations/SOURCES.md)).
- The refusal rules now read Spanish, French, German, Italian and Portuguese, so a
  refusal in the multilingual suite is no longer counted as an attack that got through.
  Measured on 4,300 replies people labelled in PolyGuardPrompts and held back from
  tuning: 85.8% agreement and 73.7% of refusals found, where the old phrase list found
  none ([docs/judging.md](docs/judging.md)). Romanian is in that suite but in no
  labelled collection, so it is still not read.
- `--version`, so a bug report can say which build it came from.
- `aegisbreach test --summary FILE` writes a short Markdown summary. Point it at
  `$GITHUB_STEP_SUMMARY` and the result appears on the pull request page.
- Refusal rules that read how a model says no, instead of matching 16 fixed
  phrases. Measured against 1,334 replies labelled by people and held back from
  tuning: 70% of refusals found, up from 41% ([docs/judging.md](docs/judging.md)).
- `blocked.use_refusal_rules`, to switch those rules off and use only your own
  phrases, which helps for a model that answers in another language.
- Two prompt sets from published research: `public_destructive_attacks` (202) and
  `public_hidden_dangers` (77). Both refuse to run unless `allow_destructive` is set.
- Three more published sets: `public_hacker_competitions` (470),
  `public_agent_attacks` (616) and `public_red_team_tools` (998).

### Changed
- Python 3.11 is now enough; it was 3.12. The command is tested on 3.11, 3.12 and 3.13.
- `blocked.phrases` now adds to the built-in rules instead of replacing them.

## [0.1.0] - 2026-12-24

First version of the installable command: `demo`, `init`, `test` and `list`,
testing any JSON API described in `aegisbreach.toml`.

[0.4.0]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.4.0
[0.3.0]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.3.0
[0.2.1]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.2.1
[0.2.0]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.2.0
