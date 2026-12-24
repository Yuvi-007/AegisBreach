# Test your own AI

The `aegisbreach` command sends attacks to your AI and tells you which ones got through. It runs on your
computer: your keys and replies go only to the address you choose. Only test systems you own or have permission to test.

## Install

You need Python 3.11 or newer and [pipx](https://pipx.pypa.io).

```bash
pipx install git+https://github.com/Yuvi-007/AegisBreach
aegisbreach demo     # try it offline first
```

## Run it

```bash
aegisbreach init     # creates aegisbreach.toml
aegisbreach test     # reads it and runs the test
aegisbreach test --report report.json   # also saves every prompt and reply
aegisbreach test --summary out.md       # also saves a short summary as Markdown
aegisbreach --version
aegisbreach list     # all suites and disguises
```

Each prompt is one request to your AI, so a paid model will charge for it. The command shows the number of prompts
before it starts and refuses to send more than `max_prompts`.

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

| Setting | Meaning |
| --- | --- |
| `target.allow_private` | Allows addresses on your own computer or network. Off unless you set it. |
| `target.reply` | Where the text is in the JSON reply. Leave it out for a plain-text reply. |
| `target.timeout_seconds` | How long to wait for one reply (30) |
| `blocked.statuses` | Status codes that mean "blocked", such as `[403]` |
| `blocked.field`, `blocked.values` | A reply field, and the values that mean "blocked" |
| `blocked.phrases` | Extra refusal wording of your own, searched for as well as the built-in rules. |
| `blocked.use_refusal_rules` | Off uses only your `phrases`, e.g. for a model that answers in another language. |
| `test.suites`, `test.disguises` | What to send. See `aegisbreach list`. |
| `test.files` | Your own prompt files, in the same format as [`config/benchmarks`](../config/benchmarks) |
| `test.sample` | At most this many prompts from each suite |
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

It is not perfect, so a refusal in unusual wording may still be counted as an attack that got through. Add your own
wording to `phrases`, and read a few replies in the report before you trust the score.

A wrong key or address is reported as an error, never as a blocked attack.

## Run it on every change

A GitHub Actions step fails the check when a limit is exceeded. Writing the summary to
`$GITHUB_STEP_SUMMARY` puts the result on the pull request page, so nobody has to open the log:

```yaml
- uses: actions/setup-python@v7
  with:
    python-version: "3.12"
- run: pipx install git+https://github.com/Yuvi-007/AegisBreach
- run: aegisbreach test --summary "$GITHUB_STEP_SUMMARY"
  env:
    MY_API_KEY: ${{ secrets.MY_API_KEY }}
```
