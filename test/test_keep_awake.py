"""Keeping a Mac awake: one helper at a time, started again when it ends, and always ended."""

from __future__ import annotations

import subprocess
import sys

import pytest

from utils import keep_awake


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch):
    """The helpers started, each a real program that only waits."""
    found: list[subprocess.Popen[bytes]] = []
    real = subprocess.Popen

    def start(_args, **options):
        found.append(real([sys.executable, "-c", "input()"], **{**options, "stdin": -1}))
        return found[-1]

    monkeypatch.setattr(keep_awake.sys, "platform", "darwin")
    monkeypatch.setattr(keep_awake.subprocess, "Popen", start)
    monkeypatch.setattr(keep_awake, "_running", None)
    yield found
    for process in found:
        process.kill()
        process.wait()
        process.stdin.close()


def test_one_helper_runs_until_it_is_no_longer_wanted(started):
    keep_awake.hold(True)
    keep_awake.hold(True)
    assert len(started) == 1
    assert started[0].poll() is None

    keep_awake.hold(False)
    keep_awake.hold(False)
    # Already waited for, so nothing is left behind.
    assert started[0].returncode is not None


def test_a_helper_that_ended_is_started_again(started):
    keep_awake.hold(True)
    started[0].kill()
    started[0].wait()
    keep_awake.hold(True)
    assert len(started) == 2
    assert started[1].poll() is None


def test_nothing_is_started_on_another_system(started, monkeypatch):
    monkeypatch.setattr(keep_awake.sys, "platform", "linux")
    keep_awake.hold(True)
    assert started == []
