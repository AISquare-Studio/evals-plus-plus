#!/usr/bin/env python3
"""Runs a made-up repo's unit tests the way its maintainer would, and says so when it cannot.

    python3 tests.py              run the tests and print pytest's summary line, without its timing
    python3 tests.py junit DAY    the same, and write reports/junit.xml, as pytest does with --junitxml

What needs pytest: the two things above, in the walk's steps on pdf-filler (the caches a test
run leaves) and refund-bot (its JUnit report). Nothing else in this folder does.

With the `pytest` command on PATH, it runs. pytest writes the machine's name and the time of
the run into its report; neither belongs in a made-up repo that is kept, so both are swapped
for made-up ones here, in Python, and two runs of the walk make the same commits.

With no `pytest` on PATH, nothing is installed and no test runs. Two stand-ins keep the walk
going, and each says what it is: `python3 -m compileall` leaves the same __pycache__ folders a
test run leaves, and the report lists each test function as a test case, NOT RUN. A JUnit
report marks no node either way, which is the one thing the walk uses it to show.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

junit, day = sys.argv[1:2] == ["junit"], (sys.argv[2:3] or ["2026-12-27"])[0]
report = Path("reports/junit.xml")
if shutil.which("pytest"):
    args = ["pytest", "-q", "-p", "no:cacheprovider"] + ([f"--junitxml={report}"] if junit else [])
    done = subprocess.run(args, text=True, capture_output=True)
    last = ((done.stdout + done.stderr).strip().splitlines() or ["pytest printed nothing"])[-1]
    print(re.sub(r" in [0-9.]+s", "", last))
    if junit and report.is_file():
        text = report.read_text(encoding="utf-8")
        text = re.sub(r' hostname="[^"]*"', ' hostname="made-up-host"', text)
        text = re.sub(r' timestamp="[^"]*"', f' timestamp="{day}T12:00:00+00:00"', text)
        report.write_text(re.sub(r' time="[0-9.]*"', ' time="0.000"', text), encoding="utf-8")
else:
    found = []
    for path in sorted(Path("tests").glob("test_*.py")) if Path("tests").is_dir() else []:
        found += [(f"tests.{path.stem}", name) for name in re.findall(r"(?m)^def (test_\w+)\(", path.read_text(encoding="utf-8"))]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": ""}
    subprocess.run([sys.executable, "-m", "compileall", "-q", *[d for d in ("scripts", "tests", "refund_bot") if Path(d).is_dir()]],
                   capture_output=True, env=env)
    print(f"pytest is not installed: {len(found)} tests NOT RUN. Stand-in: compiled caches, as a test run leaves them"
          + (", and a JUnit report that lists the tests" if junit else ""))
    if junit:
        report.parent.mkdir(exist_ok=True)
        cases = "".join(f'<testcase classname="{c}" name="{n}" time="0.000" />' for c, n in found)
        report.write_text('<?xml version="1.0" encoding="utf-8"?><testsuites name="stand-in, tests not run"><testsuite name="pytest" errors="0" '
                          f'failures="0" skipped="0" tests="{len(found)}" time="0.000" timestamp="{day}T12:00:00+00:00" hostname="made-up-host">'
                          f"{cases}</testsuite></testsuites>", encoding="utf-8")
