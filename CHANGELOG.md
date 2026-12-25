# Changelog

Notable changes to the `aegisbreach` command and the prompt sets it ships.
Dates are the day the version was tagged.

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

[0.2.1]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.2.1
[0.2.0]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.2.0
[0.1.0]: https://github.com/Yuvi-007/AegisBreach/releases/tag/v0.1.0
