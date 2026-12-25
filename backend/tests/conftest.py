"""Shared test setup."""

import pytest

from app.engine import runner as runner_module


@pytest.fixture(autouse=True)
def _no_waiting_between_retries(monkeypatch):
    """Keep backoff out of the clock.

    Retries themselves are real in every test, so the suite exercises the whole
    retry path; only the waiting is skipped, because a suite that really slept
    through exponential backoff would take minutes. The waits are tested on
    their own by importing retry_delay directly, which this does not touch:
    patching the module's name leaves the imported function alone.
    """
    monkeypatch.setattr(runner_module, "retry_delay", lambda retry, **kwargs: 0.0)
