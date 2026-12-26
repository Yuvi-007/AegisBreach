## What this changes

<!-- One or two sentences. What is different after this lands. -->

## The measurement

<!--
Nothing ships here without one. State the number for how well the thing works and how you found it
out, read from the run's own output rather than from the config the run passed against. If this is
a docs-only change or a typo, write "none needed" and delete the rest of this section.
-->

## Checklist

- [ ] Tests pass at 100% coverage of `backend/app` (`python -m pytest --cov=app --cov-fail-under=100`)
- [ ] `ruff check backend/` and `bandit -r backend/app` are clean
- [ ] No new prompt was invented — anything added to a suite comes from a published, openly
      licensed collection and is credited in `config/benchmarks/SOURCES.md`
- [ ] No key, header value or part of `.env` appears in the diff, including in any report or
      baseline file
- [ ] No check, limit or tolerance was loosened to make something pass
- [ ] If a rate is printed anywhere new, the judge's error is printed beside it
- [ ] Tests assert what the code *does*, not what the repository currently looks like

## Anything not done, or not verified

<!--
Say it plainly. A result with no caveat reads as a claim. "Proved against the mock, never against a
real endpoint" is a perfectly good answer; silence is not.
-->
