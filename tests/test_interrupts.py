"""Ctrl-C mid-run is one line and exit 130; a reader that stops early (`| head`) ends the output,
not the run. Neither prints a traceback."""

from __future__ import annotations

import signal
import subprocess
import time

from test_terminal import CLEAN_ENV, LAUNCHER, sample

SLOW = "import json, sys, time\njson.load(sys.stdin)\ntime.sleep(0.4)\nprint('ok')\n"


def start(work, *args) -> subprocess.Popen:
    return subprocess.Popen(
        ["sh", str(LAUNCHER), "run", *args],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**CLEAN_ENV, "SAMPLE_AGENT_SEED": "2"},
    )


def test_ctrl_c_mid_run_is_one_line_and_exit_130(tmp_path):
    work = sample(tmp_path, SLOW)
    p = start(work)
    assert p.stdout.readline().startswith("Evals++ ")  # the header: the run has begun
    time.sleep(1.0)
    p.send_signal(signal.SIGINT)
    out, err = p.communicate(timeout=60)
    assert p.returncode == 130, err
    [line] = err.splitlines()
    assert line.startswith("✗ Stopped after ") and " of 10 calls." in line, line
    assert line.endswith("No results file was written and no case was saved.")
    assert "Traceback" not in out + err
    assert not list((work / ".evals-plus-plus" / "runs").glob("*.json"))


def test_ctrl_c_under_json_prints_nothing_on_stdout(tmp_path):
    work = sample(tmp_path, SLOW)
    p = start(work, "--json")
    time.sleep(1.5)
    p.send_signal(signal.SIGINT)
    out, err = p.communicate(timeout=60)
    assert p.returncode == 130 and out == ""
    assert err.startswith("✗ Stopped after ") and "Traceback" not in err


def test_a_reader_that_stops_early_ends_the_output_not_the_run(tmp_path):
    work = sample(tmp_path)
    p = start(work)
    assert p.stdout.readline().startswith("Evals++ ")
    p.stdout.close()  # as `| head -1` does
    err = p.stderr.read()
    p.wait(timeout=60)
    assert p.returncode == 1  # the sample's two failures, as the full run says
    assert err == "", err
    assert list((work / ".evals-plus-plus" / "runs").glob("*.json"))


def test_an_error_into_a_closed_stderr_keeps_exit_2(tmp_path):
    p = subprocess.Popen(
        ["sh", str(LAUNCHER), "run", "--cases", "nope.json"],
        cwd=sample(tmp_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=CLEAN_ENV,
    )
    p.stderr.close()  # as `2>&1 | true` does
    p.stdout.read()
    assert p.wait(timeout=60) == 2


def test_ctrl_c_outside_a_run_says_only_that_it_stopped():
    from evals_plus_plus import screens
    from evals_plus_plus.look import Look

    assert screens.stopped(Look(), None, None) == "✗ Stopped."
