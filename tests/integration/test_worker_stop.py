"""Stopping a worker must also wait for the process that does the work.

In a Windows virtual environment python.exe is only a launcher: the process the
manager starts is the launcher, and the analysis runs in a child of it.
"""
from __future__ import annotations

import subprocess
import sys

import psutil
import pytest

from jobs import manager as M

CHILD = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
PARENT = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {CHILD!r}]).wait()"


class FakeProcess:
    """An adopted worker that records what the manager does with it."""

    def __init__(self, ends=True):
        self.ends, self.calls = ends, []

    def kill(self):
        self.calls.append("kill")

    def wait(self, timeout=None):
        assert timeout is not None and timeout <= M.KILL_WAIT_SECONDS
        self.calls.append("wait")
        if not self.ends:
            raise psutil.TimeoutExpired(timeout)


def test_kill_waits_for_the_process_behind_a_launcher():
    popen = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
    pid = None
    try:
        pid = int(popen.stdout.readline())
        assert pid != popen.pid and M.same_process(pid, None) is not None
        M.Tracked("run_x", popen.pid, popen=popen).kill()
        assert popen.poll() is not None
        assert M.same_process(pid, None) is None
    finally:
        left = M.same_process(pid, None)
        if left is not None:
            left.kill()
        if popen.poll() is None:
            popen.kill()
        popen.wait(timeout=10)
        popen.stdout.close()


@pytest.mark.parametrize("ends", [True, False])
def test_kill_waits_for_an_adopted_worker_but_not_forever(ends):
    proc = FakeProcess(ends)
    M.Tracked("run_x", 1, proc=proc).kill()        # a worker that does not end must not raise
    assert proc.calls == ["kill", "wait"]
