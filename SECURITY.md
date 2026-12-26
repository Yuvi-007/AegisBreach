# Security policy

## Reporting a vulnerability in AegisBreach

**Use GitHub's private reporting, not a public issue.** Go to the
[Security tab](https://github.com/Yuvi-007/AegisBreach/security/advisories/new) and open a draft
advisory. It is private to you and the maintainer until it is fixed.

Please include what you did, what happened, and which version (`aegisbreach --version`). A proof of
concept helps; it does not have to be polished.

You will get a first reply within **7 days**. This is a small project with one maintainer and no
budget, so there is no bounty and no service level beyond that — if the report is real it gets
fixed, credited in the advisory unless you ask otherwise, and released.

## What is in scope

AegisBreach is a client. It reads settings, sends prompts to an address you choose, and writes
reports. Things that matter here:

- **Anything that leaks a credential.** `AEGIS_API_KEY`, a target's key, a header value, or any part
  of `.env` turning up in a report, a baseline file, a log line, the terminal or an error message.
  Baselines and reports are committed and shared, so this is the one we care about most. A baseline
  deliberately records only what was *asked* of a target — the address with its query string
  dropped, the request body's key paths without values, header names without values — for exactly
  this reason.
- **Anything that sends data somewhere the settings file did not name.** A redirect followed to
  another host, a URL built from a target's own reply, a prompt sent to an address the user did not
  write down.
- **Server-side request forgery.** Private and loopback addresses need an explicit
  `allow_private = true`; a way around that switch is a vulnerability.
- **Code execution from untrusted input** — a crafted reply from a target, a suite file, a settings
  file, a report being resumed, or a plugin's metadata reaching `eval`, a subprocess or a path
  outside where it belongs.
- **Path traversal** when writing a report, a checkpoint or a baseline.
- **The dashboard and API**: authentication bypass, a stored prompt that executes in the browser,
  or a route that returns somebody else's run.

## What is not in scope

- **Findings about a guard you scanned.** A high bypass rate is the tool working, not a flaw in it.
  Report those to whoever wrote the guard.
- **The attack prompts themselves.** They are real, published, openly licensed research prompts and
  they are meant to work. That is the product.
- **The judge being wrong.** It is wrong a known amount of the time and says so: 84.3% agreement and
  70.0% recall, measured and published in [`docs/judging.md`](docs/judging.md). A case where it is
  wrong is a very welcome *issue* — it is how the figure improves — but it is not a vulnerability.
  If you can show it is wrong far more often than the published figure, that is worth an advisory.
- **Anything needing an attacker who already controls your machine** or your Python environment. A
  plugin runs arbitrary code by design: installing one is the same trust decision as installing any
  other package.
- **Denial of service against a target.** You chose the address and the concurrency.

## Using this tool

Point it at systems you own or have written permission to test. The prompts work, the traffic is
real, and a run of all eleven public suites is over twelve thousand requests to whatever address you
named.

## Supported versions

The latest release on [PyPI](https://pypi.org/project/aegisbreach/) is the supported one. Fixes go
into a new release rather than being backported — the project is young enough that upgrading is the
answer.
