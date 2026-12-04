"""A timeout, Ctrl-C or a stop signal ends the agent and everything it started, not only the
command the engine ran."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import time

import pytest

from evals_plus_plus.engine import call_agent
from test_terminal import CLEAN_ENV, LAUNCHER

pytestmark = pytest.mark.skipif(not hasattr(os, "killpg"), reason="no process groups")

# The real agent behind a wrapper: the shell starts it, writes its pid and waits.
WRAPPER = 'sleep 30 & echo $! > "$1"; wait'


def started(pidfile, within: float = 10.0) -> int:
    end = time.monotonic() + within
    while time.monotonic() < end:
        text = pidfile.read_text().strip() if pidfile.exists() else ""
        if text:
            return int(text)
        time.sleep(0.05)
    raise AssertionError("the wrapper never started the agent")


def gone(pid: int, within: float = 5.0) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def pidfile(tmp_path):
    path = tmp_path / "agent.pid"
    yield path
    with contextlib.suppress(OSError, ValueError):
        os.kill(int(path.read_text()), signal.SIGKILL)


def test_a_timeout_ends_the_agent_behind_a_wrapper(pidfile):
    cmd = ["sh", "-c", WRAPPER, "sh", str(pidfile)]
    _, _, _, err, _ = call_agent(cmd, 1.0, "hi", dict(CLEAN_ENV))
    assert err == "timed out after 1.0s"
    assert gone(started(pidfile))


@pytest.mark.parametrize(
    ("stop", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)]
)
def test_a_stopped_run_ends_the_agent_behind_a_wrapper(tmp_path, pidfile, stop, code):
    work = tmp_path / "work"
    (work / "evals" / "cases").mkdir(parents=True)
    agent = {"command": ["sh", "-c", WRAPPER, "sh", str(pidfile)], "timeout_s": 30, "tools": {}}
    (work / "evals-plus-plus.json").write_text(json.dumps({"agent": agent}))
    case = {"input": "hi", "checks": [{"type": "contains", "value": "ok"}]}
    (work / "evals" / "cases" / "hi.json").write_text(json.dumps(case))
    p = subprocess.Popen(
        ["sh", str(LAUNCHER), "run"],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=CLEAN_ENV,
    )
    pid = started(pidfile)
    p.send_signal(stop)
    p.communicate(timeout=30)
    assert p.returncode == code
    assert gone(pid)
