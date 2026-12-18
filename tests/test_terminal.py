"""The engine as a real process: on a pipe, under NO_COLOR, FORCE_COLOR and CI, and in a
pseudo-terminal at 80 and 120 columns, through the plug-in's own launcher."""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from evals_plus_plus import __version__
from evals_plus_plus.look import cells
from test_engine import SAMPLE

pty = pytest.importorskip("pty")
import fcntl  # noqa: E402
import struct  # noqa: E402
import termios  # noqa: E402

LAUNCHER = Path(__file__).resolve().parent.parent / "plugins" / "claude-code" / "scripts"
LAUNCHER = LAUNCHER / "evals-plus-plus"
SGR = re.compile(r"\x1b\[[0-9;]*m")
CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR", "CI")}


def sample(tmp_path: Path, agent_body: str | None = None) -> Path:
    # The sample's own `python3 agent.py`: a long interpreter path is a path, which the header
    # never cuts, so it could run past the width on purpose.
    work = tmp_path / "sample"
    shutil.copytree(SAMPLE, work)
    if agent_body:
        (work / "agent.py").write_text(agent_body)
        # A stand-in agent has no tools: neither the sample's mock nor its tool check applies.
        cfg = {"agent": {"command": ["python3", "agent.py"], "timeout_s": 30, "tools": {}}}
        (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
        ticket = work / "evals" / "cases" / "angry-customer-ticket.json"
        case = json.loads(ticket.read_text())
        ticket.write_text(json.dumps(dict(case, checks=[{"type": "no_refusal"}])))
    return work


def piped(work: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(LAUNCHER), "run", *args],
        cwd=work,
        capture_output=True,
        text=True,
        env={**CLEAN_ENV, "SAMPLE_AGENT_SEED": "2", **env},
        timeout=120,
    )


def in_terminal(work: Path, cols: int, *args: str, **env: str) -> tuple[str, list[float]]:
    """Every byte the run drew on a pseudo-terminal `cols` wide, and when each chunk came."""
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 50, cols, 0, 0))
        os.chdir(work)
        full = {**CLEAN_ENV, "TERM": "xterm-256color", "SAMPLE_AGENT_SEED": "2", **env}
        full.pop("COLUMNS", None)
        os.execvpe("sh", ["sh", str(LAUNCHER), "run", *args], full)
    t0, data, times = time.monotonic(), b"", []
    while True:
        ready, _, _ = select.select([fd], [], [], 30)
        if not ready:
            break
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        times.append(time.monotonic() - t0)
        data += chunk
    os.waitpid(pid, 0)
    return data.decode(), times


def final_screen(drawn: str) -> list[str]:
    """What stays on screen: each line's last redraw, without colour or line erases."""
    lines = []
    for line in drawn.replace("\r\n", "\n").split("\n"):
        lines.append(SGR.sub("", line.split("\r")[-1]).replace("\x1b[2K", ""))
    return lines


def test_piped_output_has_no_carriage_return_and_no_escape(tmp_path):
    p = piped(sample(tmp_path))
    assert p.returncode == 1 and p.stderr == ""
    assert "\r" not in p.stdout and "\x1b" not in p.stdout
    assert p.stdout.splitlines()[-1] == "Evals++ sent nothing."


def test_no_color_on_a_pipe_gives_no_escape(tmp_path):
    p = piped(sample(tmp_path), NO_COLOR="1", FORCE_COLOR="1")
    assert "\x1b" not in p.stdout + p.stderr


def test_force_color_on_a_pipe_gives_colour_and_the_piped_layout(tmp_path):
    p = piped(sample(tmp_path), FORCE_COLOR="1")
    assert "\x1b[31m✗ 2 broke\x1b[0m" in p.stdout
    assert "\r" not in p.stdout and p.stderr == ""
    plain = SGR.sub("", p.stdout)
    assert plain.splitlines()[0].endswith("build: not a git repo")
    # Only the case lines are cut: each case's whole input is in the results file.
    assert "…" not in "".join(x for x in plain.splitlines() if not re.match(r"  \d/5  ", x))


@pytest.mark.parametrize("cols", [80, 120])
def test_in_a_terminal_every_line_fits_and_the_live_line_ends_in_one_line(tmp_path, cols):
    drawn, _ = in_terminal(sample(tmp_path), cols)
    screen = final_screen(drawn)
    assert all(cells(line) <= cols for line in screen), [x for x in screen if cells(x) > cols]
    assert any(re.fullmatch(r"  Ran 10 calls in 0:\d\d\.", line) for line in screen)
    assert "\x1b[1mFAILED BOTH RUNS (2)\x1b[0m" in drawn
    assert screen[-2] == "Evals++ sent nothing."
    bar = 20 if cols >= 100 else 12
    counts = next(line for line in screen if line.startswith("✗ 2 broke"))
    assert counts.endswith("█" * round(2 / 5 * bar) + "░" * (bar - round(2 / 5 * bar)))


def test_no_color_in_a_terminal_draws_no_colour(tmp_path):
    drawn, _ = in_terminal(sample(tmp_path), 120, NO_COLOR="1")
    assert not SGR.search(drawn)
    assert "FAILED BOTH RUNS (2)" in drawn


def test_ci_in_a_terminal_draws_no_live_line(tmp_path):
    drawn, _ = in_terminal(sample(tmp_path), 120, CI="true")
    assert "\x1b[2K" not in drawn and "Ran 10 calls" not in drawn


def test_json_in_a_terminal_is_one_json_object_and_nothing_else(tmp_path):
    drawn, _ = in_terminal(sample(tmp_path), 120, "--json", FORCE_COLOR="1")
    assert "\x1b" not in drawn
    assert json.loads(drawn.replace("\r\n", "\n"))["total"] == 5


SLOW_AGENT = """\
import json, sys, time
json.load(sys.stdin)
time.sleep(1.5)
print(json.dumps({"output": "The Leeds store opens at 10:00 on Sunday."}))
"""


def test_the_first_line_comes_before_the_first_call_and_the_live_line_moves_while_it_runs(
    tmp_path,
):
    work = sample(tmp_path, SLOW_AGENT)
    for p in (work / "evals" / "cases").glob("*.json"):
        if p.stem != "store-hours-no-punt":
            p.unlink()
    drawn, times = in_terminal(work, 120)
    assert SGR.sub("", drawn).startswith(f"Evals++ {__version__} · run ")
    assert times[0] < 1.0
    one_call = drawn.split("1 of 2 calls")[0]
    assert one_call.count("\r\x1b[2K") >= 4, "the timer redraws while a slow call runs"
    assert "store-hours-no-punt run 1 · 1." in drawn
