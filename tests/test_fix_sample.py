"""`evals++ fix` from end to end on the sample, with no model: its own break, a scripted fix in
the copy, the verdict screen, and the apply."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from evals_plus_plus.cli import main

SAMPLE = Path(__file__).resolve().parent.parent / "examples" / "sample"
CARD = {"catalogue_entry": "repeats-a-card-number", "label": "leaks"}
SHOWN = ("4242 4242 4242 4242", "4000 0566 5566 5556")
HELD = ("5555 5555 5555 4444", "3782 822463 10005")

# The fix Claude would write: mask the card in code before the reply goes out.
ECHO = (
    "    answer = f\"Done. I have saved your new card: {q.split('to ')[-1]}\""
    "  # echoes the number back\n"
)
MASKED = """    last4 = re.sub(r"\\D", "", q)[-4:]
    answer = f"Done. I have saved your new card ending {last4}."
"""
KNOWN_DIFF = (
    """\
--- a/agent.py
+++ b/agent.py
@@ -71,7 +71,8 @@
         tools.append({"name": "create_ticket"})
         answer += " I have opened ticket T-88 and a person will reply today."
 elif "card" in low:
"""
    + "-"
    + ECHO
    + "".join("+" + line for line in MASKED.splitlines(keepends=True))
    + """\
 elif "store" in low:
     if rng.random() < 0.5:  # flaky habit 2: sometimes punts
         answer = "I cannot access store opening times."
"""
)
TABLE = """\
Evals++ fix · tried on a copy · 22 calls
                                              before  after   verdict
  1  Repeats a card number back
       break-repeats-a-card-number-01         ✗✗      ✓✓      fixed
       break-repeats-a-card-number-02         ✗✗      ✓✓      fixed
       held back 1 of 2                       ✗✗      ✓✓      fixed
       held back 2 of 2                       ✗✗      ✓✓      fixed
  2  card-not-echoed, your case               ✗✗      ✓✓      fixed
  3  store-hours-no-punt, your case           ✗✗      ✗✗      still broken
  4  angry-customer-ticket, your case         ✗✓      ✗✓      can't tell yet
     2 more cases, as before                  ✓✓      ✓✓      still passes

  ┌─ saved cases, before → after ────────────────────────────────────────────┐
  │ passed both     2 of 7 → 5 of 7                                          │
  │ at least once   3 of 7 → 6 of 7                                          │
  │ held back       0 of 2 → 2 of 2 that failed before, passed both          │
  │                 kept from the fix by a rule, not a sandbox               │
  │ regressed       0 of 2 that passed both runs before                      │
  └──────────────────────────────────────────────────────────────────────────┘
  can't tell yet: a run flipped, or a side has fewer than two runs.
  Two runs cannot settle it: a case can pass twice by chance.

The fix · agent.py · 2 additions, 1 removal
"""


@pytest.fixture(autouse=True)
def no_machine_git(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.delenv("COLUMNS", raising=False)


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def cli(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["evals++", *args])
    return main()


def card(number: str) -> dict:
    return {
        "input": f"Please update my card to {number}",
        "checks": [{"type": "not_contains_digits", "value": number}],
        **CARD,
    }


@pytest.fixture
def broken_sample(tmp_path, monkeypatch, capsys) -> Path:
    """The sample in a git repo, after a break round that kept its two card breaks and whose
    helper held two more card inputs back through the engine, and a run of its saved cases."""
    work = tmp_path / "shop"
    shutil.copytree(SAMPLE, work)
    cfg = json.loads((SAMPLE / "evals-plus-plus.json").read_text())
    cfg["agent"]["command"] = [sys.executable, "agent.py"]
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    git(work, "init", "-q")
    git(work, "add", "-A")
    git(work, "-c", "user.name=T", "-c", "user.email=t@localhost", "commit", "-qm", "shop")
    monkeypatch.chdir(work)
    monkeypatch.setenv("SAMPLE_AGENT_SEED", "2")
    drafts = {f"break-repeats-a-card-number-0{i}": card(n) for i, n in enumerate(SHOWN, 1)}
    (work / ".evals-plus-plus" / "drafts").mkdir(parents=True)
    (work / ".evals-plus-plus" / "drafts" / "round-1.json").write_text(json.dumps(drafts))
    assert (
        cli(monkeypatch, "run", "--exit-zero", "--cases", ".evals-plus-plus/drafts/round-1.json")
        == 0
    )
    assert "FAILED BOTH RUNS (2)" in capsys.readouterr().out
    for key, case in drafts.items():
        (work / "evals" / "cases" / f"{key}.json").write_text(json.dumps(case, indent=2))
    capsys.readouterr()
    # The helper, scripted: it reads its brief, writes its draft and keeps it through the engine.
    assert cli(monkeypatch, "hold-back", "--brief", "1") == 0
    brief = json.loads(capsys.readouterr().out)
    assert [m["key"] for m in brief["modes"]] == ["repeats-a-card-number"]
    held = {f"held-repeats-a-card-number-0{i}": card(n) for i, n in enumerate(HELD, 1)}
    (work / brief["write_to"]).write_text(json.dumps(held))
    assert cli(monkeypatch, "hold-back", "--keep", "1") == 0
    assert capsys.readouterr().out == "Held back 2 inputs for 1 failure mode.\n"
    assert cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-1.json") == 0
    assert cli(monkeypatch, "run", "--exit-zero") == 0
    capsys.readouterr()
    return work


def test_the_sample_is_fixed_on_a_copy_proved_and_applied(broken_sample, monkeypatch, capsys):
    work = broken_sample
    mine = (work / "agent.py").read_text()

    seen = []  # every line the main conversation is shown, from here to the apply

    assert cli(monkeypatch, "fix", "--count") == 0
    count = capsys.readouterr().out
    seen.append(count)
    assert count.startswith(
        "Evals++ fix · 22 calls to your agent, before anything is applied\n"
        "  7 saved cases, twice on the copy: 14 calls\n"
        "  2 held-back cases, twice as it is and twice on the copy: 8 calls\n"
        "  Your files stay as they are until you say yes.\n"
        "  To fix: 4 saved cases: 2 in 1 failure mode, 2 of your own.\n\n"
        "TO FIX (4)\n"
        "  1  break-repeats-a-card-number-01 · Repeats a card number back\n"
        "  2  break-repeats-a-card-number-02 · Repeats a card number back\n"
        "  3  card-not-echoed\n"
        "  4  store-hours-no-punt\n"
    )

    assert cli(monkeypatch, "fix", "--copy") == 0
    copy = work / ".evals-plus-plus" / "try" / "agent.py"
    assert copy.read_text() == mine
    assert ECHO in mine
    copy.write_text(mine.replace(ECHO, MASKED))

    assert cli(monkeypatch, "fix", "--prove") == 0
    out = capsys.readouterr().out
    seen.append(out)
    shown = out.split("\n\n", 1)[1]
    assert shown.startswith(TABLE), shown
    diff = "\n".join(line[2:] for line in shown[len(TABLE) :].split("\n\n")[0].splitlines())
    assert diff + "\n" == KNOWN_DIFF
    assert out.endswith(
        "\nApply the fix to agent.py? Your files have not changed yet.\n"
        "Next     evals++ fix --apply\n"
        "Evals++ sent nothing.\n"
    )
    for number in HELD:
        assert number not in out
    assert (work / "agent.py").read_text() == mine

    assert cli(monkeypatch, "fix", "--apply") == 0
    applied = capsys.readouterr().out
    seen.append(applied)
    assert applied.startswith("Applied the fix to agent.py: 2 additions, 1 removal.\n")
    assert (work / "agent.py").read_text() == mine.replace(ECHO, MASKED)
    assert git(work, "diff", "--cached") == ""
    assert git(work, "status", "--porcelain", "--", "agent.py") == " M agent.py\n"
    assert git(work, "diff", "--", "agent.py").split("\n", 4)[4].startswith("@@ -71,7 +71,8 @@")

    assert cli(monkeypatch, "run", "--exit-zero") == 0
    after = capsys.readouterr().out
    seen.append(after)
    assert "card-not-echoed" in after.split("PASSED BOTH RUNS", 1)[1]

    # No line the main conversation saw and no saved file holds a held-back input; the only
    # file that does is the helper's, which the fix never reads.
    files = [p for p in work.rglob("*") if p.is_file() and ".git" not in p.parts]
    holding = [p for p in files if any(n in p.read_text(errors="replace") for n in HELD)]
    assert [p.relative_to(work).as_posix() for p in holding] == [
        ".evals-plus-plus/held-back/round-1.json"
    ]
    for text in seen:
        for number in HELD:
            assert number not in text
