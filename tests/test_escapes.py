"""Text from a case, a drafts file, a check type, a path or an agent is data: no escape it holds
reaches the terminal, piped or on a pseudo-terminal, in a result or in an error."""

from __future__ import annotations

import json
import re
import subprocess

from test_terminal import CLEAN_ENV, LAUNCHER, in_terminal, piped, sample

# A window title, a clipboard write and a clear screen.
EVIL = "\x1b]0;PWNED\x07\x1b]52;c;SGVsbG8=\x07\x1b[2J"
OURS = re.compile(r"\x1b\[[0-9;]*m|\r\x1b\[2K")  # Evals++'s own colour and line erase


def assert_clean(text: str) -> None:
    assert "PWNED" in text or "SGVsbG8" in text or "nope" in text, text[:300]
    rest = OURS.sub("", text)
    assert "\x1b" not in rest and "\x07" not in rest, repr(rest[:300])


def drafts(work, mapping) -> str:
    (work / "drafts.json").write_text(json.dumps(mapping))
    return "drafts.json"


def failing(key: str) -> dict:
    return {
        key: {"input": "where is order 1042?", "checks": [{"type": "contains", "value": "nope"}]}
    }


def test_a_drafts_key_piped_and_on_a_terminal(tmp_path):
    work = sample(tmp_path)
    path = drafts(
        work, {**failing("ok-" + EVIL + "-key"), "pass-" + EVIL: {"input": "hi", "checks": []}}
    )
    p = piped(work, "--cases", path)
    assert p.returncode == 1
    assert_clean(p.stdout + p.stderr)
    drawn, _ = in_terminal(work, 100, "--cases", path)
    assert_clean(drawn)


def test_a_check_type(tmp_path):
    work = sample(tmp_path)
    path = drafts(work, {"k": {"input": "hi", "checks": [{"type": "contains" + EVIL}]}})
    p = piped(work, "--cases", path)
    assert p.returncode == 2 and p.stdout == ""
    assert_clean(p.stderr)
    drawn, _ = in_terminal(work, 100, "--cases", path)
    assert_clean(drawn)


def test_a_case_file_name(tmp_path):
    work = sample(tmp_path)
    case = failing("x")["x"]
    (work / "evals" / "cases" / ("named-" + EVIL + ".json")).write_text(json.dumps(case))
    p = piped(work)
    assert_clean(p.stdout + p.stderr)
    drawn, _ = in_terminal(work, 100)
    assert_clean(drawn)


def test_a_case_file_that_is_not_json_names_its_path_cleanly(tmp_path):
    work = sample(tmp_path)
    (work / "evals" / "cases" / ("broken-" + EVIL + ".json")).write_text("{nope")
    p = piped(work)
    assert p.returncode == 2
    assert_clean(p.stderr)


def test_a_cases_path_that_is_not_there(tmp_path):
    work = sample(tmp_path)
    p = piped(work, "--cases", "nowhere-" + EVIL)
    assert p.returncode == 2
    assert_clean(p.stderr)


def test_an_agent_answer_and_the_agent_command(tmp_path):
    body = f"import json, sys\njson.load(sys.stdin)\nprint('nope said ' + {EVIL!r})\n"
    work = sample(tmp_path, body)
    # A file that is there is a value the command is shown with.
    (work / ("rules-" + EVIL)).write_text("x")
    command = ["python3", "agent.py", "--rules=rules-" + EVIL]
    agent = {"command": command, "timeout_s": 30, "tools": {}}
    cfg = {"agent": agent}
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    path = drafts(work, failing("k"))
    p = piped(work, "--cases", path)
    assert_clean(p.stdout + p.stderr)
    drawn, _ = in_terminal(work, 100, "--cases", path)
    assert_clean(drawn)


def test_a_typed_argument(tmp_path):
    p = subprocess.run(
        ["sh", str(LAUNCHER), "run", "--" + EVIL],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=CLEAN_ENV,
        timeout=60,
    )
    assert p.returncode == 2
    assert_clean(p.stderr)
