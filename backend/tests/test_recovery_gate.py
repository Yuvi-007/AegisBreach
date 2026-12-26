"""Windows may terminate the interpreter before reaching its launcher."""

import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.settings_file import load_settings


def test_gate_requires_zero_errors_and_recognizes_mock_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    gate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/gate_survive_contact.py"))
    path = gate["settings_file"](tmp_path, 8911, 1, 500, 3)
    settings = load_settings(path)
    assert settings.blocked.statuses == [403]
    assert settings.limits.errors == 0


@pytest.mark.parametrize("state", ["interrupted", "still_running", "finished"])
def test_windows_launcher_race(tmp_path, monkeypatch, state):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    gate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/gate_survive_contact.py"))
    progress = tmp_path / "results.progress"
    progress.write_text("header\nresult\n", encoding="utf-8")
    proc = Mock(pid=101, returncode=0 if state == "finished" else 1)
    proc.poll.return_value = None
    if state == "still_running":
        proc.communicate.side_effect = subprocess.TimeoutExpired("worker", 5)
    kill = subprocess.CompletedProcess(["taskkill.exe"], 255)
    run_until = gate["run_until"]
    monkeypatch.setitem(run_until.__globals__, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(subprocess, "Popen", Mock(return_value=proc))
    monkeypatch.setattr(subprocess, "run", Mock(return_value=kill))
    if state == "interrupted":
        assert run_until(["worker"], progress, 1, 5) == 1
    else:
        with pytest.raises(subprocess.CalledProcessError):
            run_until(["worker"], progress, 1, 5)
    proc.communicate.assert_called_once_with(timeout=5)
