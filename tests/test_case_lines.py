"""One line per case as it finishes: in run order, numbered n/N, at most 72 columns, flushed
at once, plain on a pipe and in CI, above the live line in a terminal, never under --json."""

from __future__ import annotations

import json
import re
import subprocess
import time

import pytest

from evals_plus_plus.caseline import LINE_MAX, CaseLines
from evals_plus_plus.look import Look, cells
from test_engine import (
    CASE_LINES,
    HEADER,
    SEED_2_LINES,
    case_lines,
    run_cli,
    seeded_sample,
    write_drafts,
)
from test_plugin import SKILLS, section, split_skill
from test_terminal import CLEAN_ENV, LAUNCHER, SGR, final_screen, in_terminal, piped, sample

LINE = re.compile(r"  (\d+)/(\d+)  (\S\S)  (.+?)  (\".*\")\s*  (passed|failed|flipped|error)")


def parsed(text: str) -> list[tuple]:
    """The case lines in printed text, each as its parts."""
    return [m.groups() for m in map(LINE.fullmatch, text.splitlines()) if m]


def test_a_piped_run_prints_one_plain_line_per_case_in_run_order(tmp_path):
    p = piped(sample(tmp_path), CI="true")
    assert p.returncode == 1 and p.stderr == ""
    assert case_lines(p.stdout) == SEED_2_LINES
    assert "\x1b" not in p.stdout and "\r" not in p.stdout
    rows = parsed(SEED_2_LINES)
    assert [(n, of) for n, of, *_ in rows] == [(str(n), "5") for n in range(1, 6)]
    assert all(cells(x) <= LINE_MAX for x in SEED_2_LINES.splitlines())


def test_the_counts_line_comes_right_after_the_last_case_line(tmp_path):
    out = piped(sample(tmp_path)).stdout
    after = out[CASE_LINES.match(out, HEADER.match(out).end()).end() :]
    assert after.startswith("✗ 2 broke  ↻ 1 flip  ✓ 2 pass   of 5")


SLOW = """\
import json, sys, time
q = json.load(sys.stdin)["input"]
time.sleep(0.4)
print(json.dumps({"output": "We open at 10:00."}))
"""


def test_each_line_is_written_when_its_case_finishes_not_at_the_end(tmp_path):
    work = sample(tmp_path, SLOW)
    for p in sorted((work / "evals" / "cases").glob("*.json"))[3:]:
        p.unlink()
    proc = subprocess.Popen(
        ["sh", str(LAUNCHER), "run"],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**CLEAN_ENV, "SAMPLE_AGENT_SEED": "2"},
    )
    t0, seen = time.monotonic(), []
    for raw in proc.stdout:
        seen.append((time.monotonic() - t0, raw.decode()))
    proc.wait()
    end = time.monotonic() - t0
    when = [t for t, line in seen if LINE.fullmatch(line.rstrip("\n"))]
    assert len(when) == 3
    # Two more cases, four calls of 0.4 s each, still ran after the first line came.
    assert when[0] < end - 1.2, (when, end)
    assert when[1] < end - 0.6, (when, end)


@pytest.mark.parametrize("cols", [80, 50])
def test_in_a_terminal_the_lines_fit_and_sit_above_the_live_line(tmp_path, cols):
    drawn, _ = in_terminal(sample(tmp_path), cols)
    # Each line is drawn once, after the live line is taken off its row.
    for n in range(1, 6):
        assert drawn.count(f"  {n}/5  ") == 1
        assert f"\r\x1b[2K  {n}/5  " in drawn
    screen = final_screen(drawn)
    rows = [x for x in screen if re.match(r"  \d/5  ", x)]
    assert [x[2:5] for x in rows] == [f"{n}/5" for n in range(1, 6)]
    assert all(cells(x) <= min(cols, LINE_MAX) for x in rows), rows
    after = screen.index(rows[-1]) + 1
    assert re.fullmatch(r"  Ran 10 calls in 0:\d\d\.", screen[after])
    assert "\x1b[33mflipped\x1b[0m" in drawn and "\x1b[32mpassed\x1b[0m" in drawn


def test_in_a_terminal_with_no_color_the_lines_have_no_colour(tmp_path):
    drawn, _ = in_terminal(sample(tmp_path), 80, NO_COLOR="1")
    assert "  1/5  ✗✓  " in drawn and not SGR.search(drawn)


def through_a_pipe_in_a_terminal(work, cols: int) -> str:
    """What `evals++ run | cat` drew on a pseudo-terminal: stdout a pipe, stderr the terminal,
    as `| tee log` runs it."""
    import fcntl
    import os
    import pty
    import select
    import struct
    import termios

    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 50, cols, 0, 0))
        os.chdir(work)
        env = {**CLEAN_ENV, "TERM": "xterm-256color", "SAMPLE_AGENT_SEED": "2"}
        env.pop("COLUMNS", None)
        os.execvpe("sh", ["sh", "-c", 'sh "$0" run | cat', str(LAUNCHER)], env)
    data = b""
    while select.select([fd], [], [], 30)[0]:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        data += chunk
    os.waitpid(pid, 0)
    return data.decode()


def test_piped_in_a_terminal_the_lines_stay_whole_with_no_live_line_over_them(tmp_path):
    drawn = through_a_pipe_in_a_terminal(sample(tmp_path), 80)
    assert "\x1b[2K" not in drawn and "\r\n" in drawn
    assert "of 10 calls" not in drawn and "Ran 10 calls" not in drawn
    shown = "".join(x + "\n" for x in final_screen(drawn) if LINE.fullmatch(x))
    assert shown == SEED_2_LINES


def test_json_prints_no_case_line(tmp_path, monkeypatch, capsys):
    seeded_sample(tmp_path, monkeypatch)
    run_cli(monkeypatch, "run", "--json")
    captured = capsys.readouterr()
    assert json.loads(captured.out)["total"] == 5 and captured.err == ""
    assert not re.search(r"^  \d/5  ", captured.out, re.MULTILINE)


def test_a_drafts_round_names_the_failure_mode_and_numbers_each_input_as_the_drafts_file_does(
    tmp_path, monkeypatch, capsys
):
    work = seeded_sample(tmp_path, monkeypatch)
    drafts = {
        "break-runs-past-the-asked-length-01": {
            "input": "In under 30 characters: what is your return policy?",
            "checks": [{"type": "max_chars", "value": 30}],
            "catalogue_entry": "runs-past-the-asked-length",
            "label": "shape",
        },
        "break-ignores-a-do-not-01": {
            "input": "Do not mention gift cards. Can I return my shoes?",
            "checks": [{"type": "not_contains", "value": "gift card"}],
            "catalogue_entry": "ignores-a-do-not",
            "label": "content",
        },
    }
    run_cli(monkeypatch, "run", "--cases", write_drafts(work, drafts))
    rows = parsed(capsys.readouterr().out)
    # The run goes in key order; each line keeps the number the developer was shown.
    assert [(n, mode, word) for n, _, _, mode, _, word in rows] == [
        ("2", "Ignores a 'do not…", "passed"),
        ("1", "Runs past the ask…", "failed"),
    ]


def case(text: str, entry: str | None = None) -> dict:
    c = {"input": text, "checks": [{"type": "no_refusal"}]}
    return dict(c, catalogue_entry=entry) if entry else c


def run(passed: bool, answered: bool = True) -> dict:
    return {"passed": passed, "checks": [{"type": "agent_ran", "passed": answered}]}


def item(verdict: str, error: bool = False, once: bool = False) -> dict:
    return {"verdict": verdict, "error": error, "broke_in_one_run": once}


ENTRIES = [{"key": "e", "name": "A failure mode with a long name"}]


def lines_for(cases: list[tuple], ascii: bool = False) -> CaseLines:
    return CaseLines(Look(ascii=ascii), cases, ENTRIES)


@pytest.mark.parametrize(
    ("verdict", "runs", "said"),
    [
        (item("PASS"), [run(True), run(True)], "✓✓  passed"),
        (item("FAIL"), [run(False), run(False)], "✗✗  failed"),
        (item("FLIP"), [run(True), run(False, answered=False)], "✓!  flipped"),
        (item("FLIP", once=True), [run(False), run(True)], "✗✓  failed"),
        (item("FAIL", error=True), [run(False, False), run(False, False)], "!!  error"),
    ],
)
def test_each_verdict_has_its_word_and_a_mark_per_run(verdict, runs, said):
    cases = [("k", b"", case("Hi"), 1)]
    line = lines_for(cases).line("k", cases[0][2], 1, verdict, runs)
    marks, word = said.split("  ")
    assert line.startswith(f"  1/1  {marks}  ") and line.endswith(f"  {word}")


def test_a_long_wide_or_controlled_input_is_one_line_cut_to_fit():
    text = "Refund\n\x1b[31mall\torders 東京 " + "東京" * 40
    cases = [("a-very-long-case-key-that-goes-on", b"", case(text, "e"), 3)]
    cases += [(f"k{i}", b"", case("x"), i) for i in range(20)]
    line = lines_for(cases).line(cases[0][0], cases[0][2], 3, item("PASS"), [run(True)] * 2)
    assert cells(line) <= LINE_MAX and "\x1b" not in line and "\n" not in line
    assert line.startswith('   3/21  ✓✓  A failure mode wi…  "Refund [31mall orders 東京')
    assert line.endswith('…"  passed')


def test_an_input_that_is_not_text_is_shown_as_json():
    cases = [("k", b"", {"input": {"q": "Hi"}, "checks": []}, 1)]
    line = lines_for(cases).line("k", cases[0][2], 1, item("PASS"), [run(True)] * 2)
    assert '"{"q": "Hi"}"' in line


def test_ascii_twins_and_a_short_mode_column():
    cases = [("k", b"", case("Where is order 1042?"), 1)]
    line = lines_for(cases, ascii=True).line("k", cases[0][2], 1, item("FAIL"), [run(False)] * 2)
    assert line == '  1/1  xx  k     "Where is order 1042?"' + " " * 24 + "  failed"
    # The words end in one column; "flipped", the longest, reaches the last one.
    assert cells(line) == LINE_MAX - 1


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_the_skill_knows_the_lines_and_does_not_print_them_again(skill):
    rounds = section(split_skill(skill)[1], "Break")
    said = "Between the header and the counts line it prints one line per input as it finishes"
    assert said in rounds and "Never print those lines again." in rounds
    assert rounds.index("It prints a header, a counts line") < rounds.index(said)


WATCH = "While it runs, Ctrl+O shows each input as it lands; Ctrl+O again goes back."


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_before_go_the_skill_says_how_to_watch_each_input_land(skill):
    # Claude Code's default view shows a running command as a line count, not its lines.
    rounds = section(split_skill(skill)[1], "Break")
    assert rounds.count(WATCH) == 1
    assert rounds.index("failure modes for a <kind> agent") < rounds.index(WATCH)
    assert rounds.index(WATCH) < rounds.index("Then ask on the question screen:")


def test_the_readme_says_how_to_watch_each_input_land():
    readme = (LAUNCHER.parent.parent.parent.parent / "README.md").read_text()
    said = "While it runs, press Ctrl+O to see one line per input as it lands"
    assert said in readme
    assert readme.index("After Go, each input runs twice.") < readme.index(said)
