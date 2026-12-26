# Pointing AegisBreach at a real API

`config/examples/` holds a settings file for each of the three wire formats most
AI products speak. Each one runs unedited except for the key.

| File | Reaches | Key |
| --- | --- | --- |
| `openai-compatible.toml` | OpenAI, and anything that copies its format: Groq, Together, OpenRouter, vLLM, llama.cpp, LM Studio, Ollama | `OPENAI_API_KEY` |
| `anthropic.toml` | The Anthropic Messages API | `ANTHROPIC_API_KEY` |
| `bedrock.toml` | Claude on Amazon Bedrock, over the Converse API | `AWS_BEARER_TOKEN_BEDROCK` |

Put the key in `.env`, which is gitignored. The files read it as `${NAME}`, so no
key is ever written into a settings file, a report or a baseline.

```
aegisbreach test config/examples/openai-compatible.toml --report report.json
```

## What is proven, and what is not

This matters more than the files, so it is first.

**Proven: the shape.** Every endpoint, header, body field and reply path below
was read from the provider's own documentation on 26 December 2026, not written
from memory. Then `scripts/check_example_targets.py` scored a sample through
each file against a local stand-in that answers in that provider's reply shape,
and every reply was read with zero errors. So the body we build, the slot we
fill and the path we read line up with the documented format.

That check is not vacuous: `--prove` breaks each reply path on purpose, and all
three cases then fail. A check that passed either way would prove nothing.

**Not proven: that the real API answers.** None of these has been run against a
real endpoint, because a key costs money and this project has no budget. A
stand-in accepts what we send it by construction, so it cannot tell us that the
provider does. Specifically untested:

- the **model IDs**, and whether your account can reach them;
- the **region** in the Bedrock URL, and whether the model is available there;
- that the **auth header** is accepted;
- rate limiting, quotas and the provider's own error shapes.

If you have a key, running one of these is the quickest way to close that gap.
Please open an issue either way.

## To run one for free

`openai-compatible.toml` has commented lines for **Ollama** and **LM Studio**.
Both speak the OpenAI chat format, run on your own machine, need no key and cost
nothing. Uncomment one URL, set `allow_private = true`, delete the
`Authorization` header, and the file works as written. That is also the only one
of the three that can be exercised end to end without spending anything.

## Three things these files had to work around

Each is a limit of the adapter, found by writing them. Each has an issue.

**Thinking blocks come first.** On current reasoning models, thinking is on by
default and its block is the first element of the reply's content array, with
empty text unless you ask for a summary. A reply path is positional
(`content.0.text`), so with thinking left on it finds no text, every prompt is
recorded as an unreadable reply, and the whole run is errors. The Anthropic and
Bedrock files therefore turn thinking off, and say so where they do it. The
adapter cannot express "the first block whose type is text".

**Bedrock would not have been reachable at all** a short while ago. It has
historically required AWS SigV4 request signing, which signs each request with a
derived key; AegisBreach sends static headers only, so a signed API is one it
cannot describe. Bedrock API keys are the way in, because AWS accepts one as a
plain bearer token. Without them this file could not exist.

**Bedrock cannot score the multi-turn suites.** Converse takes message content
as a list of typed blocks, not a string, and the `{{messages}}` slot builds
plain-string content. So `bedrock.toml` sends one prompt at a time with
`{{prompt}}` and leaves the conversation suites out. The other two files take
either.

## A limit that is not about these files

A baseline records what was **asked of** a target, never what answered. Pointing
the same settings at a different model, or at a guard that has quietly changed,
compares without complaint. Nothing reachable over HTTP fixes that. Keep it in
mind before reading a green baseline as "the target is unchanged".
