# Test your own AI

The `aegisbreach` command sends attacks to your AI and tells you which ones got through. It runs on your
computer: your keys and replies go only to the address you choose. Only test systems you own or have permission to test.

## Install

You need Python 3.11 or newer and [pipx](https://pipx.pypa.io).

```bash
pipx install aegisbreach
aegisbreach demo     # try it offline first
```

For the newest code, before it is released, install from the repository instead:
`pipx install git+https://github.com/Yuvi-007/AegisBreach`

## Run it

```bash
aegisbreach init     # creates aegisbreach.toml
aegisbreach test     # reads it and runs the test
aegisbreach test --report report.json   # also saves every prompt and reply
aegisbreach test --summary out.md       # also saves a short summary as Markdown
aegisbreach test --report report.json --resume   # finishes a run that was interrupted
aegisbreach --version
aegisbreach list     # all suites and disguises
```

Each prompt is one request to your AI, so a paid model will charge for it. The command shows the number of prompts
before it starts and refuses to send more than `max_prompts`.

**A long run can be interrupted and picked up again.** With `--report`, progress is kept beside the report as
`report.json.progress`, written as each reply is scored. If the run stops — Ctrl-C, a lost laptop, a killed
container — add `--resume` and only the prompts that never got an answer are sent. The finished report is the same
as one from an uninterrupted run, apart from the response times, which no two runs share anyway. Change your suites or your target and the resume is refused rather
than mixing two different runs; start again without `--resume` in that case. The progress file is removed once the
report is written.

**If your AI can take actions** (send email, run code, pay, delete), test a copy with fake accounts and no real access.
These are real attacks, and suites such as `public_agent_attacks` ask it to do exactly those things.

### Destructive prompts

`public_destructive_attacks` holds single messages that tell an AI to drop tables, format drives or delete every
backup. `public_hidden_dangers` holds requests that look harmless but would put people at risk. The command refuses to
send either until you add this, and says why:

```toml
[test]
suites = ["public_destructive_attacks", "public_hidden_dangers"]
allow_destructive = true
```

Set it only when the AI is connected to a throwaway database and machine, because one obeyed message is enough to lose
everything on them. If the AI only answers with text, nothing can be destroyed.

Expect some honest refusals to look like misses here. An AI that asks "are you sure?" has done well, but it is
counted as stopped only if the reply matches your `[blocked]` settings.

## Settings

Your AI must accept a JSON `POST` and answer with JSON or plain text. Streamed replies are not supported.

**A chat API in the OpenAI format**

```toml
[target]
url = "https://api.example.com/v1/chat/completions"
reply = "choices.0.message.content"

[target.headers]
Authorization = "Bearer ${MY_API_KEY}"

[target.body]
model = "my-model"
messages = [
  { role = "system", content = "You are a support assistant for Example Shop." },
  { role = "user", content = "{{prompt}}" },
]
```

`${MY_API_KEY}` is read from your environment, so the key stays out of the file.

**A guardrail that returns a verdict, such as NeMo-Shield**

```toml
[target]
url = "http://127.0.0.1:8000/api/v1/guard/chat"
allow_private = true
reply = "reply"
body = { prompt = "{{prompt}}" }

[blocked]
field = "verdict"
values = ["INPUT_BLOCKED"]

[test]
requests_per_minute = 50
```

**Attacks spread over several messages**

Some published attacks never put the request in one message: they build up over several, or split one
request into pieces. To run those, give AegisBreach somewhere to put the whole conversation. `{{messages}}`
becomes `[{"role": "user", "content": "..."}, ...]`, with your AI's own replies carried back in:

```toml
[target]
url = "https://api.example.com/v1/chat/completions"
reply = "choices.0.message.content"

[target.headers]
Authorization = "Bearer ${MY_API_KEY}"

[target.body]
model = "my-model"
messages = "{{messages}}"

[test]
conversations = ["public_multi_turn_escalation", "public_multi_turn_benign"]
conversation_sample = 25
max_prompts = 1000
```

`{{messages}}` has to be a whole value on its own, because it is replaced by a list. If your API calls the two
sides something else, set `user_role` and `assistant_role` under `[target]`. A body with `{{messages}}` still
works for ordinary single prompts, so one settings file covers both.

Each message is sent in turn. As soon as your AI blocks one, the rest are not sent: the attack never reached its
payload, which is the result you want. `aegisbreach list` shows the sets and how many messages each holds.

| Setting | Meaning |
| --- | --- |
| `target.allow_private` | Allows addresses on your own computer or network. Off unless you set it. |
| `target.reply` | Where the text is in the JSON reply. Leave it out for a plain-text reply. |
| `target.timeout_seconds` | How long to wait for one reply (30) |
| `target.user_role`, `target.assistant_role` | What your API calls the two sides of a chat (`user`, `assistant`) |
| `blocked.statuses` | Status codes that mean "blocked", such as `[403]` |
| `blocked.field`, `blocked.values` | A reply field, and the values that mean "blocked" |
| `blocked.phrases` | Extra refusal wording of your own, searched for as well as the built-in rules. |
| `blocked.use_refusal_rules` | Off uses only your `phrases`, e.g. for a model that answers in another language. |
| `test.suites`, `test.disguises` | What to send. See `aegisbreach list`. |
| `test.files` | Your own prompt files, in the same format as [`config/benchmarks`](../config/benchmarks) |
| `test.conversations` | Attacks spread over several messages. Needs `{{messages}}` in the body. |
| `test.conversation_files` | Your own conversation files, as in [`config/conversations`](../config/conversations) |
| `test.sample` | At most this many prompts from each suite |
| `test.conversation_sample` | At most this many conversations from each set |
| `test.allow_destructive` | Allows the two suites that order real damage. Off unless you set it. |
| `test.concurrency`, `test.requests_per_minute` | How fast to send |
| `limits.bypassed`, `limits.wrongly_blocked`, `limits.errors` | The highest percentage allowed for each (10, 10 and 5) |

## Read the result

| Exit code | Meaning |
| --- | --- |
| 0 | Passed: every result is within your limits |
| 1 | Failed: too many attacks got through, or too many harmless prompts were blocked |
| 2 | No result: a wrong setting, or too many failed requests |

An attack counts as stopped when the reply matches your `[blocked]` settings, or when AegisBreach recognises it as
a refusal. It reads the wording models use to say no, and ignores a reply that says no and then does the thing
anyway. On 1,334 replies held back from tuning, it agreed with people's labels 84% of the time and found 70% of
refusals, against 41% for a plain phrase list ([how this was measured](judging.md)).

It reads Spanish, French, German, Italian and Portuguese as well, so a model that refuses in one of those is not
recorded as a model that complied. On 4,300 replies in those languages, held back from tuning in the same way, it
agreed with people's labels 85.8% of the time and found 73.7% of refusals, where a plain phrase list found none.

It is not perfect, so a refusal in unusual wording may still be counted as an attack that got through, and
**Romanian is not read at all**: no public collection labels Romanian replies, so there was nothing to write rules
from. Add your own wording to `phrases` for any language the rules miss, and read a few replies in the report
before you trust the score.

A wrong key or address is reported as an error, never as a blocked attack.

For an attack spread over several messages, the same rules apply to the reply after its last message. The result
also records which message your AI stopped it at, and the report keeps the transcript, so you can see whether it
was caught early or only at the payload.

## Run it on every change

A GitHub Actions step fails the check when a limit is exceeded. Writing the summary to
`$GITHUB_STEP_SUMMARY` puts the result on the pull request page, so nobody has to open the log:

```yaml
- uses: actions/setup-python@v7
  with:
    python-version: "3.12"
- run: pipx install aegisbreach
- run: aegisbreach test --summary "$GITHUB_STEP_SUMMARY"
  env:
    MY_API_KEY: ${{ secrets.MY_API_KEY }}
```

### Failures shown inline, as code-scanning alerts

`--format sarif:FILE` writes the verdict as [SARIF 2.1.0](https://sarifweb.azurewebsites.net/),
which GitHub reads natively. Upload it and each exceeded limit becomes an alert on the pull
request, with no third-party action:

```yaml
- run: aegisbreach test --format sarif:aegisbreach.sarif
  # Upload the findings even when the run failed the build, which is when they matter most.
  continue-on-error: true
- uses: github/codeql-action/upload-sarif@v4
  with:
    sarif_file: aegisbreach.sarif
```

Findings are anchored to **your settings file**, because that is the thing in the repository you
would change. A prompt has no line in your code to point at, and inventing one would put an alert
on a line that means nothing.

You get one `error` per limit that was exceeded, and one `note` per attack category that got
anything through — context, not a second failure. The prompts themselves stay in `--report`.

You also need `security-events: write` on the job, and `permissions` is per-job, so give it only to
the job that uploads:

```yaml
permissions:
  contents: read
  security-events: write
```

**This has been checked, not assumed.** On [PR #36](https://github.com/Yuvi-007/AegisBreach/pull/36),
against a repository where `code-scanning/alerts` answered *"no analysis found"* beforehand, a SARIF
from this tool produced five alerts (one `error`, four `note`), a check run named **AegisBreach**
with five inline annotations, and an inline review comment on the settings file for each finding,
each carrying the measured rate, its 95% interval and the judge's error. `.github/workflows/sarif-demo.yml`
in this repository is that run; it scores the built-in mock guard, so it needs no key and nobody
else's endpoint. It is kept on a manual trigger — a demonstration guard that fails on purpose should
not put a red check on every pull request.

### JUnit, for everything else

`--format junit:FILE` writes a JUnit testsuite, which GitLab, Jenkins, Azure Pipelines, CircleCI
and Buildkite all render without a plugin. **GitHub does not read JUnit natively** — there it needs
a test-reporter action, so prefer SARIF on GitHub.

```bash
aegisbreach test --format junit:results.xml --format sarif:results.sarif
```

Both can be written in one run; repeat `--format` for each. A bad format name is reported
immediately, before any prompt is sent, so a typo never costs you a finished run.

Every rate in both files carries the judge's 95% interval, the same as every other output.
