"""A bad agent setup or an unreadable case is one line and exit 2 before any call, never a
traceback; exit 1 means only that some inputs failed both runs."""

from __future__ import annotations

import json

import pytest

from test_terminal import piped, sample

BAD_CONFIGS = [
    ({"agent": {"command": ["no-such-agent-xyz"]}}, "cannot be found: no-such-agent-xyz"),
    ({"agent": {"command": ["./missing.sh"]}}, "cannot be found: ./missing.sh"),
    ({"agent": {"command": ["python3", "agent.py"], "timeout_s": "fast"}}, "timeout_s must be"),
    ({"agent": {"command": ["python3", "agent.py"], "timeout_s": 0}}, "timeout_s must be"),
    ({"agent": {"command": ["python3", "agent.py"], "timeout_s": True}}, "timeout_s must be"),
    ({"agent": {"command": []}}, "must be a list of words"),
    ({"agent": {"command": ["python3", 7]}}, "must be a list of words"),
    ([1], "must be a JSON object"),
]


def one_error(p, said: str) -> None:
    assert p.returncode == 2, p.stderr
    assert p.stdout == ""
    assert "Traceback" not in p.stderr
    first, *rest = p.stderr.splitlines()
    assert first.startswith("✗ ") and said in p.stderr and "Nothing ran." in p.stderr
    assert rest[-1].endswith("Exit 2.")


@pytest.mark.parametrize(("config", "said"), BAD_CONFIGS)
def test_a_bad_agent_setup_is_one_line_and_exit_2(tmp_path, config, said):
    work = sample(tmp_path)
    (work / "evals-plus-plus.json").write_text(json.dumps(config))
    for args in ((), ("--json",)):
        p = piped(work, *args)
        one_error(p, said)
    assert not (work / ".evals-plus-plus").exists()


def test_a_folder_named_like_a_case_is_one_line_and_exit_2(tmp_path):
    work = sample(tmp_path)
    (work / "evals" / "cases" / "x.json").mkdir()
    one_error(piped(work), "x.json cannot be read")


def test_an_answer_that_is_not_utf8_is_that_calls_error_and_the_run_goes_on(tmp_path):
    body = (
        "import json, sys\n"
        "q = json.load(sys.stdin)['input']\n"
        "if 'return' in q.lower():\n"
        "    sys.stdout.buffer.write(b'caf\\xe9 au lait')\n"
        "else:\n"
        "    print('The Leeds store opens at 10:00 on Sunday.')\n"
    )
    work = sample(tmp_path, body)
    p = piped(work)
    assert p.returncode == 1 and p.stderr == "" and "Traceback" not in p.stdout
    assert "  !  " in p.stdout and "agent_ran: output is not UTF-8 (both runs)" in p.stdout
    assert p.stdout.endswith("Evals++ sent nothing.\n")
    j = json.loads(piped(work, "--json").stdout)
    assert j["total"] == 5 and len(j["cases"]) == 5
