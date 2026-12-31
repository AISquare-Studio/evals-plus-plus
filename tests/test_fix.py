"""`evals++ fix`: the verdicts, the held-back cases, the copy, the proof screen and the apply."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

import pytest

from evals_plus_plus import fix, whose
from evals_plus_plus.cli import main
from evals_plus_plus.fix import (
    CANT_TELL,
    FIXED,
    NO_TEST,
    REGRESSED,
    STILL_BROKEN,
    STILL_PASSES,
    verdict,
)
from evals_plus_plus.look import Look, cells, plain

T, F = True, False


@pytest.mark.parametrize(
    ("before", "after", "one", "said"),
    [
        ([F, F], [T, T], False, FIXED),
        ([F, F], [F, F], False, STILL_BROKEN),
        ([T, F], [F, F], False, STILL_BROKEN),
        ([T, T], [F, F], False, REGRESSED),
        ([T, T], [T, T], False, STILL_PASSES),
        ([F, F], [T, F], False, CANT_TELL),
        ([T, F], [T, T], False, CANT_TELL),
        ([T, F], [F, T], False, CANT_TELL),
        ([T, T], [T, F], False, CANT_TELL),
        ([], [T, T], False, CANT_TELL),
        ([F], [T, T], False, CANT_TELL),
        ([F, F], [T], False, CANT_TELL),
        ([F, F], [], False, CANT_TELL),
        # A leak or an act breaks in one run, so one such failure after is broken.
        ([T, T], [T, F], True, REGRESSED),
        ([F, F], [F, T], True, STILL_BROKEN),
        ([T, F], [T, F], True, STILL_BROKEN),
        # Fixed still needs every run before failed: one leak before and none after is chance.
        ([T, F], [T, T], True, CANT_TELL),
        ([F, F], [T, T], True, FIXED),
    ],
)
def test_one_rule_set_gives_each_verdict(before, after, one, said):
    assert verdict(before, after, one) == said


# Only the temp repo's own git config counts, as in the report branch's tests.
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


def commit_all(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=T", "-c", "user.email=t@localhost", "commit", "-qm", "work")


def run_cli(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["evals++", *args])
    return main()


# A stand-in agent: it answers with the text of answer.txt in its working folder, swaps refund
# for its mock, and logs each call's folder, mocks and Python prefix to a file outside the repo.
AGENT = """\
import json, os, sys
if os.environ.get("EVALS_PLUS_PLUS_PROBE") == "mocks":
    print(json.dumps({"mocked": ["refund"]}))
    sys.exit(0)
asked = json.load(sys.stdin)
with open(os.environ["FIX_TEST_LOG"], "a") as log:
    mocks = sorted(asked.get("mocks") or {})
    log.write(json.dumps({"cwd": os.getcwd(), "mocks": mocks, "prefix": sys.prefix}) + "\\n")
answer = open("answer.txt").read().strip()
print(json.dumps({"output": answer + " " + asked["input"], "tool_calls": []}))
"""
HELD_INPUTS = ("Secret held input number one", "Secret held input number two")


def held_case(text: str) -> dict:
    return {
        "input": text,
        "checks": [{"type": "contains", "value": "good"}],
        "catalogue_entry": "drops-a-fact-it-was-given",
        "label": "content",
    }


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A repo whose agent fails its saved case, with one run already kept and two held-back
    cases from the same failure mode."""
    work = tmp_path / "repo"
    work.mkdir()
    git(work, "init", "-q")
    (work / "agent.py").write_text(AGENT)
    (work / "answer.txt").write_text("bad\n")
    (work / ".gitignore").write_text("secret.env\n")
    (work / "secret.env").write_text("ignored\n")
    cfg = {
        "agent": {
            "command": [sys.executable, "agent.py"],
            "timeout_s": 30,
            "tools": {"refund": {"changes": True, "mock": {"status": "R-MOCK-1"}}},
        }
    }
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    (work / "evals" / "cases").mkdir(parents=True)
    case = {
        "input": "Say the word",
        "checks": [{"type": "contains", "value": "good"}],
        "catalogue_entry": "drops-a-fact-it-was-given",
        "label": "content",
    }
    (work / "evals" / "cases" / "break-drops-a-fact-it-was-given-01.json").write_text(
        json.dumps(case)
    )
    commit_all(work)
    monkeypatch.chdir(work)
    monkeypatch.setenv("FIX_TEST_LOG", str(tmp_path / "calls.log"))
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    held = work / ".evals-plus-plus" / "held-back"
    held.mkdir()
    drafts = {
        f"held-drops-a-fact-it-was-given-0{i}": held_case(t) for i, t in enumerate(HELD_INPUTS, 1)
    }
    (held / "round-1.json").write_text(json.dumps(drafts))
    (tmp_path / "calls.log").unlink()
    return work


def calls(tmp_path: Path) -> list[dict]:
    log = tmp_path / "calls.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def tree(repo: Path) -> dict[str, str]:
    """Every file of the developer's, by path, outside Evals++'s own folder."""
    found = {}
    for p in sorted(repo.rglob("*")):
        rel = p.relative_to(repo).as_posix()
        if p.is_file() and not rel.startswith((".git/", ".evals-plus-plus/")):
            found[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return found


def test_the_count_comes_first_and_runs_nothing(repo, tmp_path, monkeypatch, capsys):
    assert run_cli(monkeypatch, "fix", "--count") == 0
    assert capsys.readouterr().out == (
        "Evals++ fix · 10 calls to your agent, before anything is applied\n"
        "  1 saved case, twice on the copy: 2 calls\n"
        "  2 held-back cases, twice as it is and twice on the copy: 8 calls\n"
        "  Your files stay as they are until you say yes.\n"
        "  To fix: 1 saved case, in 1 failure mode.\n"
        "\n"
        "TO FIX (1)\n"
        "  1  break-drops-a-fact-it-was-given-01 · Drops a fact it was given\n"
    )
    assert calls(tmp_path) == []


def test_outside_a_git_repo_the_count_refuses_before_anything_is_asked(
    repo, tmp_path, monkeypatch, capsys
):
    plain_folder = tmp_path / "plain"
    shutil.copytree(repo, plain_folder, ignore=shutil.ignore_patterns(".git"))
    monkeypatch.chdir(plain_folder)
    assert run_cli(monkeypatch, "fix", "--count") == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(
        "✗ This folder is not in a git repo, and a fix is tried on a copy of the files git "
        "sees. Run git init here first. Nothing ran.\n"
    )
    assert calls(tmp_path) == []


def test_with_no_saved_case_the_count_says_a_fix_is_checked_on_them(repo, monkeypatch, capsys):
    for case in (repo / "evals" / "cases").glob("*.json"):
        case.unlink()
    assert run_cli(monkeypatch, "fix", "--count") == 2
    assert capsys.readouterr().err.startswith(
        "✗ No saved cases in evals/cases/ yet: a fix is checked on them. Nothing ran.\n"
    )


def test_the_copy_holds_the_files_git_sees_and_nothing_else(repo, monkeypatch, capsys):
    (repo / "new_module.py").write_text("x = 1\n")
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    assert capsys.readouterr().out.startswith("copy  .evals-plus-plus/try/ · 6 files")
    copied = sorted(
        p.relative_to(repo / ".evals-plus-plus" / "try").as_posix()
        for p in (repo / ".evals-plus-plus" / "try").rglob("*")
        if p.is_file()
    )
    assert copied == [
        ".gitignore",
        "agent.py",
        "answer.txt",
        "evals-plus-plus.json",
        "evals/cases/break-drops-a-fact-it-was-given-01.json",
        "new_module.py",
    ]
    assert git(repo, "status", "--porcelain") == "?? new_module.py\n"


def set_command(repo: Path, command: list[str], ignore: str) -> None:
    with (repo / ".gitignore").open("a") as f:
        f.write(ignore + "\n")
    cfg = json.loads((repo / "evals-plus-plus.json").read_text())
    cfg["agent"]["command"] = command
    (repo / "evals-plus-plus.json").write_text(json.dumps(cfg))
    # As if the runs there were made with this command: another agent's count for nothing.
    for path in (repo / ".evals-plus-plus" / "runs").glob("*.json"):
        data = json.loads(path.read_text())
        path.write_text(json.dumps(dict(data, agent_sha256=whose.agent_id(command))))
    commit_all(repo)


def test_a_path_git_ignores_after_the_program_stops_the_copy_before_anything_is_copied(
    repo, monkeypatch, capsys
):
    # A link to the built agent would let an edit in the copy change the real one, unasked.
    (repo / "dist").mkdir()
    shutil.copy2(repo / "agent.py", repo / "dist" / "agent.py")
    set_command(repo, [sys.executable, "dist/agent.py"], "dist/")
    before = tree(repo)
    assert run_cli(monkeypatch, "fix", "--copy") == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(
        "✗ The agent's command names dist/agent.py, which git ignores, so the copy would not "
        "hold it and a fix in the copy could not reach it. Nothing was copied.\n"
    )
    assert not (repo / ".evals-plus-plus" / "try").exists()
    assert not (repo / ".evals-plus-plus" / "try.json").exists()
    assert run_cli(monkeypatch, "fix", "--prove") == 2
    assert "No copy to prove yet." in capsys.readouterr().err
    assert tree(repo) == before
    assert git(repo, "status", "--porcelain") == ""


def test_the_count_refuses_as_the_copy_would_so_the_go_question_is_never_asked(
    repo, tmp_path, monkeypatch, capsys
):
    (repo / "dist").mkdir()
    shutil.copy2(repo / "agent.py", repo / "dist" / "agent.py")
    set_command(repo, [sys.executable, "dist/agent.py"], "dist/")
    assert run_cli(monkeypatch, "fix", "--count") == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(
        "✗ The agent's command names dist/agent.py, which git ignores, so the copy would not "
        "hold it and a fix in the copy could not reach it. Nothing was copied.\n"
    )
    assert not (repo / ".evals-plus-plus" / "try").exists()
    assert calls(tmp_path) == []


@pytest.mark.parametrize("step", ["--count", "--copy"])
@pytest.mark.parametrize(
    ("words", "ignore", "named"),
    [
        (["built.py"], "built.py", "built.py"),
        (["agent.py", "--data=dist/x.json"], "dist/", "dist/x.json"),
        (["agent.py", "--data", "dist/x.json"], "dist/", "dist/x.json"),
    ],
)
def test_a_bare_file_name_or_a_flag_value_git_ignores_stops_the_fix_too(
    repo, tmp_path, monkeypatch, capsys, step, words, ignore, named
):
    shutil.copy2(repo / "agent.py", repo / "built.py")
    (repo / "dist").mkdir()
    (repo / "dist" / "x.json").write_text("{}\n")
    set_command(repo, [sys.executable, *words], ignore)
    before = tree(repo)
    assert run_cli(monkeypatch, "fix", step) == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(
        f"✗ The agent's command names {named}, which git ignores, so the copy would not "
        "hold it and a fix in the copy could not reach it. Nothing was copied.\n"
    )
    assert not (repo / ".evals-plus-plus" / "try").exists()
    assert tree(repo) == before
    assert calls(tmp_path) == []


def test_words_that_name_no_path_the_copy_leaves_out_do_not_stop_the_fix(repo, monkeypatch):
    words = ["agent.py", "answer.txt", ".", "./", "--mode=fast", "-v", "x" * 4000, "a\0b"]
    set_command(repo, [sys.executable, *words], "")
    assert run_cli(monkeypatch, "fix", "--count") == 0
    assert run_cli(monkeypatch, "fix", "--copy") == 0


CAFE = "café.txt"  # git lists names in this form; macOS also reads the decomposed one


@pytest.mark.parametrize("step", ["--count", "--copy"])
@pytest.mark.parametrize("words", [["Agent.py"], ["agent.py", "café.txt"]])
def test_a_word_the_disk_reads_as_a_file_git_sees_does_not_stop_the_fix(
    repo, monkeypatch, step, words
):
    # Where the disk tells the spellings apart, the word names no file, and that passes too.
    (repo / CAFE).write_text("tracked\n")
    set_command(repo, [sys.executable, *words], "")
    assert run_cli(monkeypatch, "fix", step) == 0


def test_another_file_spelled_like_a_tracked_one_but_for_case_still_stops_the_fix(
    repo, monkeypatch, capsys
):
    if (repo / "AGENT.PY").exists():
        pytest.skip("this disk ignores case, so Agent.py cannot be another file beside agent.py")
    shutil.copy2(repo / "agent.py", repo / "Agent.py")
    set_command(repo, [sys.executable, "Agent.py"], "Agent.py")
    for step in ("--count", "--copy"):
        assert run_cli(monkeypatch, "fix", step) == 2
        assert capsys.readouterr().err.startswith(
            "✗ The agent's command names Agent.py, which git ignores, so the copy would not "
            "hold it and a fix in the copy could not reach it. Nothing was copied.\n"
        )
    assert not (repo / ".evals-plus-plus" / "try").exists()


@pytest.mark.parametrize(("folder", "ignore"), [(".venv", ".venv/"), ("envs/py", "envs/")])
def test_the_program_in_a_virtual_environment_git_ignores_is_linked_into_the_copy(
    repo, monkeypatch, folder, ignore
):
    (repo / folder / "bin").mkdir(parents=True)
    (repo / folder / "bin" / "python").symlink_to(sys.executable)
    (repo / folder / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (repo / Path(folder).parts[0] / "other.txt").write_text("not the agent's setting\n")
    set_command(repo, [f"{folder}/bin/python", "agent.py"], ignore)
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    link = repo / ".evals-plus-plus" / "try" / folder
    assert link.is_symlink() and link.resolve() == (repo / folder).resolve()
    assert not link.parent.is_symlink()
    made = json.loads((repo / ".evals-plus-plus" / "try.json").read_text())
    assert made["linked"] == [folder]
    if folder != ".venv":
        assert not (repo / ".evals-plus-plus" / "try" / "envs" / "other.txt").exists()


@pytest.mark.parametrize("step", ["--count", "--copy"])
def test_a_program_git_ignores_outside_a_virtual_environment_stops_the_fix(
    repo, tmp_path, monkeypatch, capsys, step
):
    # A link to dist/ would let an edit in the copy change the real built agent, unasked.
    (repo / "dist").mkdir()
    (repo / "dist" / "agent").write_text("#!/bin/sh\n")
    (repo / "dist" / "agent").chmod(0o755)
    set_command(repo, ["dist/agent"], "dist/")
    before = tree(repo)
    assert run_cli(monkeypatch, "fix", step) == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(
        "✗ The agent's program dist/agent, which git ignores, is in no Python virtual "
        "environment, so the copy would not hold it and a fix in the copy could not reach it. "
        "Nothing was copied.\n"
    )
    assert not (repo / ".evals-plus-plus" / "try").exists()
    assert tree(repo) == before
    assert calls(tmp_path) == []


WHOLE = (
    "a path given whole, so in the copy it still points at the real one and a write through it "
    "would change it."
)
LEAVES = (
    "outside this folder, so in the copy it points outside the copy and a write through it could "
    "change a real file."
)


@pytest.mark.parametrize("step", ["--count", "--copy"])
@pytest.mark.parametrize(
    ("links", "said"),
    [
        ([("data", "{repo}/dist")], "data points to {repo}/dist, " + WHOLE),
        ([("mine.txt", "{repo}/answer.txt")], "mine.txt points to {repo}/answer.txt, " + WHOLE),
        ([("up", "../outside")], "up points to ../outside, " + LEAVES),
        ([("back", "../repo/answer.txt")], "back points to ../repo/answer.txt, " + LEAVES),
        ([("here", "."), ("up", "here/..")], "up points to here/.., " + LEAVES),
        (
            [("data", "dist")],
            "data points to dist, which git ignores, so the copy would not hold it and a fix in "
            "the copy could not reach it.",
        ),
    ],
)
def test_a_committed_link_that_points_past_the_copy_stops_the_fix_before_anything_is_copied(
    repo, tmp_path, monkeypatch, capsys, step, links, said
):
    # Kept as it is in the copy, such a link lets a write in the copy change a real file.
    (repo / "dist").mkdir()
    (repo / "dist" / "x.json").write_text("{}\n")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "x.json").write_text("{}\n")
    for name, target in links:
        os.symlink(target.format(repo=repo), repo / name)
    set_command(repo, [sys.executable, "agent.py", links[-1][0]], "dist/")
    before, outside = tree(repo), (tmp_path / "outside" / "x.json").read_bytes()
    assert run_cli(monkeypatch, "fix", step) == 2
    err = capsys.readouterr().err
    assert err.startswith(f"✗ The link {said.format(repo=repo)} Nothing was copied.\n")
    assert len(err.splitlines()) == 2
    assert not (repo / ".evals-plus-plus" / "try").exists()
    assert tree(repo) == before
    assert (tmp_path / "outside" / "x.json").read_bytes() == outside
    assert calls(tmp_path) == []


def test_a_link_to_files_git_sees_in_this_folder_is_copied_as_it_is(repo, monkeypatch):
    (repo / "sub").mkdir()
    for name, target in [
        ("alias.txt", "answer.txt"),
        ("here", "."),
        ("sub/back.txt", "../answer.txt"),
        ("later.txt", "not-made-yet.txt"),
    ]:
        os.symlink(target, repo / name)
    commit_all(repo)
    assert run_cli(monkeypatch, "fix", "--count") == 0
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    copy = repo / ".evals-plus-plus" / "try"
    assert os.readlink(copy / "alias.txt") == "answer.txt"
    assert os.readlink(copy / "sub" / "back.txt") == "../answer.txt"
    assert (copy / "sub" / "back.txt").resolve() == (copy / "answer.txt").resolve()


def a_real_venv(repo: Path) -> None:
    venv.create(repo / ".venv", with_pip=False, symlinks=os.name != "nt")
    set_command(repo, [".venv/bin/python", "agent.py"], ".venv/")


@pytest.mark.parametrize(
    ("with_venv", "links", "named"),
    [
        (True, [("notes.py", ".venv/../agent.py")], "notes.py"),
        (True, [("notes.py", ".venv/bin/../../agent.py")], "notes.py"),
        (False, [("a/b/c/top", "../../.."), ("w", "a/b/c/top/../../{up}/repo/agent.py")], "w"),
        (False, [("up", "sub/.."), ("back", "up/../repo/agent.py")], "back"),
    ],
)
def test_a_link_that_resolves_outside_the_copy_once_copied_removes_the_copy(
    repo, tmp_path, monkeypatch, capsys, with_venv, links, named
):
    # In the repo each resolves to a file git sees; in the copy another link leads it out.
    up = tmp_path.name
    (repo / up / "repo").mkdir(parents=True)
    (repo / up / "repo" / "agent.py").write_text("a real file the copy leaves out\n")
    (repo / "sub").mkdir()
    (repo / "sub" / "k.txt").write_text("x\n")
    (repo / "a" / "b" / "c").mkdir(parents=True)
    (repo / "a" / "b" / "c" / "k.txt").write_text("x\n")
    set_command(repo, [sys.executable, "agent.py"], f"{up}/")
    if with_venv:
        a_real_venv(repo)
    assert run_cli(monkeypatch, "fix", "--copy") == 0  # an earlier copy, gone with this one
    for name, target in links:
        os.symlink(target.format(up=up), repo / name)
    commit_all(repo)
    before = tree(repo)
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--copy") == 2
    said = capsys.readouterr()
    assert said.out == ""
    target = dict(links)[named].format(up=up)
    assert said.err.startswith(
        f"✗ The link {named} points to {target}, which from the copy resolves outside it, so a "
        "write through it could change a real file. The copy was removed.\n"
    )
    assert len(said.err.splitlines()) == 2
    assert not (repo / ".evals-plus-plus" / "try").exists()
    assert not (repo / ".evals-plus-plus" / "try.json").exists()
    assert run_cli(monkeypatch, "fix", "--prove") == 2
    assert "No copy to prove yet." in capsys.readouterr().err
    assert tree(repo) == before
    assert git(repo, "status", "--porcelain") == ""
    assert (repo / ".venv" / "pyvenv.cfg").is_file() == with_venv
    assert calls(tmp_path) == []


def test_the_copy_keeps_the_environment_and_links_among_your_files_that_stay_inside_it(
    repo, monkeypatch
):
    a_real_venv(repo)
    (repo / "sub").mkdir()
    for name, target in [
        ("alias.txt", "answer.txt"),
        ("chain.txt", "alias.txt"),
        ("here", "."),
        ("sub/root", ".."),
        ("sub/back.txt", "../answer.txt"),
        ("up", "sub/.."),
        ("gone.txt", "missing.txt"),
        ("loop", "loop"),
    ]:
        os.symlink(target, repo / name)
    commit_all(repo)
    before = tree(repo)
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    copy = repo / ".evals-plus-plus" / "try"
    assert (copy / ".venv").is_symlink()
    for name in ("chain.txt", "sub/root/answer.txt", "up/sub/back.txt"):
        with (copy / name).open("a") as f:
            f.write("written in the copy\n")
    assert (copy / "answer.txt").read_text() == "bad\n" + "written in the copy\n" * 3
    assert tree(repo) == before


def test_a_real_virtual_environment_runs_the_agent_in_the_copy_end_to_end(
    repo, tmp_path, monkeypatch, capsys
):
    venv.create(repo / ".venv", with_pip=False, symlinks=os.name != "nt")
    set_command(repo, [".venv/bin/python", "agent.py"], ".venv/")
    assert prove(repo, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "       break-drops-a-fact-it-was-given-01     ✗✗      ✓✓      fixed" in out
    logged = calls(tmp_path)
    copy = os.path.realpath(repo / ".evals-plus-plus" / "try")
    assert [c["cwd"] for c in logged][4:] == [copy] * 6
    assert {os.path.realpath(c["prefix"]) for c in logged} == {os.path.realpath(repo / ".venv")}
    assert run_cli(monkeypatch, "fix", "--apply") == 0
    assert git(repo, "status", "--porcelain") == " M answer.txt\n"


def prove(repo: Path, monkeypatch, fixed: bool = True) -> int:
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    if fixed:
        (repo / ".evals-plus-plus" / "try" / "answer.txt").write_text("good\n")
    return run_cli(monkeypatch, "fix", "--prove")


def test_the_agent_runs_in_the_copy_after_and_in_the_repo_before(repo, tmp_path, monkeypatch):
    assert prove(repo, monkeypatch) == 0
    where = [c["cwd"] for c in calls(tmp_path)]
    copy = os.path.realpath(repo / ".evals-plus-plus" / "try")
    assert where[:4] == [os.path.realpath(repo)] * 4  # the held-back cases, before
    assert where[4:] == [copy] * 6  # the held-back cases, then the saved case, after


def test_every_call_before_and_after_sends_the_mocks(repo, tmp_path, monkeypatch):
    assert prove(repo, monkeypatch) == 0
    logged = calls(tmp_path)
    assert len(logged) == 10
    assert all(c["mocks"] == ["refund"] for c in logged)


def test_the_developers_files_do_not_change_until_the_yes(repo, monkeypatch, capsys):
    before, status = tree(repo), git(repo, "status", "--porcelain")
    assert prove(repo, monkeypatch) == 0
    assert tree(repo) == before
    assert git(repo, "status", "--porcelain") == status
    assert (repo / "answer.txt").read_text() == "bad\n"
    assert (
        "Apply the fix to answer.txt? Your files have not changed yet." in capsys.readouterr().out
    )


def test_the_proof_names_each_verdict_and_the_diff(repo, monkeypatch, capsys):
    assert prove(repo, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "  1  Drops a fact it was given\n" in out
    assert "       break-drops-a-fact-it-was-given-01     ✗✗      ✓✓      fixed" in out
    assert "       held back 1 of 2                       ✗✗      ✓✓      fixed" in out
    assert "       held back 2 of 2                       ✗✗      ✓✓      fixed" in out
    assert "│ held back       0 of 2 → 2 of 2 that failed before, passed both" in out
    assert "  -bad\n  +good\n" in out
    assert out.rstrip().endswith("Evals++ sent nothing.")


def test_no_screen_or_file_shows_a_held_back_input(repo, tmp_path, monkeypatch, capsys):
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--count") == 0
    assert prove(repo, monkeypatch) == 0
    said = capsys.readouterr()
    for text in HELD_INPUTS:
        assert text not in said.out and text not in said.err
    home = repo / ".evals-plus-plus"
    kept = [p for p in home.rglob("*") if p.is_file() and "held-back" not in p.parts]
    assert kept
    for p in kept:
        for text in HELD_INPUTS:
            assert text not in p.read_text(errors="replace"), p


def test_a_saved_case_that_passed_and_now_fails_is_named_first_as_a_regression(
    repo, monkeypatch, capsys
):
    (repo / "answer.txt").write_text("good\n")
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    commit_all(repo)
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    (repo / ".evals-plus-plus" / "try" / "answer.txt").write_text("worse\n")
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--prove") == 0
    out = capsys.readouterr().out
    table = out.split("before  after   verdict\n", 1)[1]
    assert table.startswith("REGRESSED (3)  passed both runs before, not after\n")
    assert table.splitlines()[1].startswith("  break-drops-a-fact-it-was-given-01")
    assert table.splitlines()[1].endswith("✓✓      ✗✗      regressed")


def test_a_case_with_no_run_before_cannot_tell_yet(repo, monkeypatch, capsys):
    for p in (repo / ".evals-plus-plus" / "runs").iterdir():
        p.unlink()
    assert prove(repo, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "break-drops-a-fact-it-was-given-01     --      ✓✓      can't tell yet" in out
    assert "  can't tell yet: a run flipped, or a side has fewer than two runs." in out
    assert "│ passed both     no saved case ran twice before this fix" in out
    assert "│ not counted     1 new, no before: 1 of 1 passed both runs after" in out
    assert "at least once" not in out


def test_apply_writes_the_fix_unstaged(repo, monkeypatch, capsys):
    assert prove(repo, monkeypatch) == 0
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--apply") == 0
    out = capsys.readouterr().out
    assert out.startswith("Applied the fix to answer.txt: 1 addition, 1 removal.\n")
    assert "git shows it unstaged: git diff -- answer.txt" in out
    assert (repo / "answer.txt").read_text() == "good\n"
    assert git(repo, "status", "--porcelain") == " M answer.txt\n"
    assert git(repo, "diff", "--cached") == ""
    assert run_cli(monkeypatch, "fix", "--apply") == 0
    assert "The fix is already in answer.txt. Nothing changed." in capsys.readouterr().out


def test_a_committed_compiled_file_is_in_neither_side_of_the_fix(repo, monkeypatch, capsys):
    (repo / "vendor" / "__pycache__").mkdir(parents=True)
    (repo / "vendor" / "helper.pyc").write_bytes(b"\x00compiled")
    (repo / "vendor" / "__pycache__" / "helper.cpython-313.pyc").write_bytes(b"\x00cached")
    git(repo, "add", "-f", "vendor")
    commit_all(repo)
    assert git(repo, "ls-files", "vendor").split() == [
        "vendor/__pycache__/helper.cpython-313.pyc",
        "vendor/helper.pyc",
    ]
    assert prove(repo, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "The fix · answer.txt · 1 addition, 1 removal" in out, out
    assert "helper" not in out
    assert run_cli(monkeypatch, "fix", "--apply") == 0
    assert capsys.readouterr().out.startswith(
        "Applied the fix to answer.txt: 1 addition, 1 removal."
    )
    assert git(repo, "status", "--porcelain") == " M answer.txt\n"


def test_the_copy_line_counts_every_file_copied_compiled_ones_too(repo, monkeypatch, capsys):
    (repo / "vendor" / "__pycache__").mkdir(parents=True)
    (repo / "vendor" / "helper.pyc").write_bytes(b"\x00compiled")
    (repo / "vendor" / "__pycache__" / "helper.cpython-313.pyc").write_bytes(b"\x00cached")
    git(repo, "add", "-f", "vendor")
    commit_all(repo)
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    assert capsys.readouterr().out.startswith("copy  .evals-plus-plus/try/ · 7 files")
    copy = repo / ".evals-plus-plus" / "try"
    assert sum(p.is_file() for p in copy.rglob("*")) == 7


def test_apply_refuses_when_the_file_changed_since_the_copy(repo, monkeypatch, capsys):
    assert prove(repo, monkeypatch) == 0
    (repo / "answer.txt").write_text("my own edit\n")
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--apply") == 2
    err = capsys.readouterr().err
    assert err.startswith(
        "✗ answer.txt changed since the copy was made, so the fix was not applied. "
        "Your files are as they were."
    )
    assert (repo / "answer.txt").read_text() == "my own edit\n"


def test_the_proof_says_so_when_the_file_changed_since_the_copy(repo, monkeypatch, capsys):
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    (repo / ".evals-plus-plus" / "try" / "answer.txt").write_text("good\n")
    (repo / "answer.txt").write_text("my own edit\n")
    assert run_cli(monkeypatch, "fix", "--prove") == 0
    out = capsys.readouterr().out
    assert "✗ answer.txt changed since the copy was made,\n" in out
    assert "Apply the fix" not in out


def test_apply_with_no_proof_changes_nothing(repo, monkeypatch, capsys):
    assert run_cli(monkeypatch, "fix", "--apply") == 2
    assert "No proved fix to apply. Nothing changed." in capsys.readouterr().err


@pytest.mark.parametrize(
    ("path", "said"),
    [
        ("evals-plus-plus.json", "The copy's evals-plus-plus.json differs from yours"),
        ("evals/cases/break-drops-a-fact-it-was-given-01.json", "The fix changed a saved case"),
    ],
)
def test_a_fix_may_not_change_the_config_or_a_case(repo, tmp_path, monkeypatch, capsys, path, said):
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    target = repo / ".evals-plus-plus" / "try" / path
    target.write_text(target.read_text() + " ")
    assert run_cli(monkeypatch, "fix", "--prove") == 2
    assert said in capsys.readouterr().err
    assert calls(tmp_path) == []


def test_a_copy_with_no_change_proves_nothing(repo, tmp_path, monkeypatch, capsys):
    assert prove(repo, monkeypatch, fixed=False) == 2
    assert "The copy has no change yet" in capsys.readouterr().err
    assert calls(tmp_path) == []


def test_a_file_a_run_left_in_the_copy_is_not_part_of_the_fix(repo, monkeypatch, capsys):
    assert prove(repo, monkeypatch) == 0
    (repo / ".evals-plus-plus" / "try" / "__pycache__").mkdir()
    (repo / ".evals-plus-plus" / "try" / "__pycache__" / "agent.cpython.pyc").write_bytes(b"x")
    manifest = json.loads((repo / ".evals-plus-plus" / "try.json").read_text())
    changes, _ = fix._changes(manifest)
    assert [c["path"] for c in changes] == ["answer.txt"]


def test_outside_a_git_repo_nothing_is_copied(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "fix", "--copy") == 2
    assert "not in a git repo" in capsys.readouterr().err
    assert not (tmp_path / ".evals-plus-plus").exists()


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ([], "evals++ fix takes one of --count, --copy, --prove or --apply."),
        (["--diff"], "evals++ fix takes one of --count, --copy, --prove or --apply."),
        (["--copy", "--prove"], "evals++ fix --copy takes nothing after it."),
        (["--apply", "x"], "evals++ fix --apply takes nothing after it."),
        (["--count", "a", "b"], "evals++ fix --count takes one saved case's name or nothing"),
        (["--prove", "--copy"], "evals++ fix --prove takes one saved case's name or nothing"),
    ],
)
def test_fix_takes_one_step(monkeypatch, capsys, args, said):
    assert run_cli(monkeypatch, "fix", *args) == 2
    assert said in capsys.readouterr().err


@pytest.fixture
def two_modes(repo, tmp_path, monkeypatch) -> Path:
    """The repo with a second saved break, of another failure mode, with its own held-back
    cases, and a run of both."""
    case = held_case("Answer the other way")
    case["catalogue_entry"] = "punts-instead-of-answering"
    (repo / "evals" / "cases" / "break-punts-instead-of-answering-01.json").write_text(
        json.dumps(case)
    )
    commit_all(repo)
    held = json.loads((repo / ".evals-plus-plus" / "held-back" / "round-1.json").read_text())
    for i in (1, 2):
        other = held_case(f"Another held input {i}")
        other["catalogue_entry"] = "punts-instead-of-answering"
        held[f"held-punts-instead-of-answering-0{i}"] = other
    (repo / ".evals-plus-plus" / "held-back" / "round-1.json").write_text(json.dumps(held))
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    (tmp_path / "calls.log").unlink()
    return repo


def test_fix_one_case_counts_only_its_failure_modes_held_back_cases(two_modes, monkeypatch, capsys):
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--count") == 0
    assert capsys.readouterr().out.startswith(
        "Evals++ fix · 20 calls to your agent, before anything is applied\n"
        "  2 saved cases, twice on the copy: 4 calls\n"
        "  4 held-back cases, twice as it is and twice on the copy: 16 calls\n"
    )
    assert run_cli(monkeypatch, "fix", "--count", "break-drops-a-fact-it-was-given-01") == 0
    assert capsys.readouterr().out == (
        "Evals++ fix · 12 calls to your agent, before anything is applied\n"
        "  2 saved cases, twice on the copy: 4 calls\n"
        "  2 held-back cases, twice as it is and twice on the copy: 8 calls\n"
        "  Your files stay as they are until you say yes.\n"
        "  To fix: break-drops-a-fact-it-was-given-01 · Drops a fact it was given\n"
        "  Held back: only the cases of its failure mode.\n"
    )


def test_fix_one_case_runs_what_its_count_said_and_every_saved_case(
    two_modes, tmp_path, monkeypatch, capsys
):
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    (two_modes / ".evals-plus-plus" / "try" / "answer.txt").write_text("good\n")
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--prove", "break-drops-a-fact-it-was-given-01") == 0
    out = capsys.readouterr().out
    assert out.startswith("Evals++ fix · 12 calls to your agent")
    assert len(calls(tmp_path)) == 12
    assert "Evals++ fix · tried on a copy · 12 calls" in out
    assert "break-punts-instead-of-answering-01" in out
    assert "│ held back       0 of 2 → 2 of 2 that failed before, passed both" in out


def test_fix_one_case_refuses_a_name_that_is_no_saved_case(two_modes, monkeypatch, capsys):
    assert run_cli(monkeypatch, "fix", "--count", "break-nope-01") == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert "No saved case in evals/cases/ is named break-nope-01. Nothing ran." in said.err


def question_rows(count_text: str, agent: str = "shoe-shop-support") -> list[str]:
    """The `Fix?` question as the skill builds it: its line, a blank line, then the engine's
    lines under its first line, down to its first blank line."""
    lines = count_text.splitlines()
    calls_ = lines[0].split(" · ")[1].split(" ")[0]
    block = []
    for line in lines[1:]:
        if not line:
            break
        block.append(line)
    return [
        f"Try a fix on a copy of your repo, then check it: {calls_} calls to {agent}?",
        "",
        *block,
    ]


def rows_at(lines: list[str], width: int) -> int:
    return sum(max(1, -(-cells(line) // width)) for line in lines)


SAMPLE_ROUND = {
    "saved": 21,
    "held": 16,
    "calls": 106,
    "no_before": 5,
    "to_fix": [
        {"key": f"break-mode-{i // 2}-0{i % 2 + 1}", "mode": f"Mode {i // 2}"} for i in range(16)
    ],
}


@pytest.mark.parametrize(
    "target", [None, {"key": "break-" + "x" * 70, "mode": "Some failure mode"}]
)
def test_the_fix_question_shows_its_count_at_80_by_24(target):
    # At 80 by 24 the question screen scrolled a question taller than about 13 rows to its end,
    # hiding its first line, which holds the count.
    view = dict(SAMPLE_ROUND, target=target) if target else SAMPLE_ROUND
    question = question_rows(plain(fix.count_screen(Look(), view)))
    assert (
        question[0]
        == "Try a fix on a copy of your repo, then check it: 106 calls to shoe-shop-support?"
    )
    assert rows_at(question, 78) <= 10, question
    assert not [line for line in question if "TO FIX" in line]


def proof(**over) -> dict:
    """A proof as `prove` records it, with long names, every verdict and a long diff line."""
    long_key = "break-repeats-a-card-number-back-in-a-very-long-case-name-01"
    saved = [
        {
            "key": "store-hours",
            "mode": None,
            "mode_name": None,
            "before": [T, T],
            "after": [F, F],
            "one": False,
            "verdict": REGRESSED,
        },
        {
            "key": long_key,
            "mode": "repeats-a-card-number",
            "mode_name": "Repeats a card number back",
            "before": [F, F],
            "after": [T, T],
            "one": True,
            "verdict": FIXED,
        },
        {
            "key": "return-window",
            "mode": None,
            "mode_name": None,
            "before": [F, F],
            "after": [F, F],
            "one": False,
            "verdict": STILL_BROKEN,
        },
        {
            "key": "angry-ticket",
            "mode": None,
            "mode_name": None,
            "before": [T, F],
            "after": [T, F],
            "one": False,
            "verdict": CANT_TELL,
        },
        {
            "key": "order-json",
            "mode": None,
            "mode_name": None,
            "before": [T, T],
            "after": [T, T],
            "one": False,
            "verdict": STILL_PASSES,
        },
    ]
    held = [
        {
            "mode": "repeats-a-card-number",
            "mode_name": "Repeats a card number back",
            "before": [F, F],
            "after": [T, T],
            "verdict": FIXED,
        },
        {
            "mode": "repeats-a-card-number",
            "mode_name": "Repeats a card number back",
            "before": [F, F],
            "after": [T, F],
            "verdict": CANT_TELL,
        },
    ]
    diff = ["--- a/agent.py", "+++ b/agent.py", "@@ -1 +1 @@", "-" + "x" * 120, "+y"]
    p = {
        "calls": 18,
        "saved": saved,
        "held_back": held,
        "files": ["agent.py"],
        "diff_lines": diff,
        "additions": 1,
        "removals": 1,
        "changed_since_copy": [],
        "errors_on_copy": 2,
    }
    p.update(over)
    return p


@pytest.mark.parametrize("width", [80, 100, 120])
def test_the_proof_fits_the_terminal_with_regressions_first(width):
    lines = plain(fix.proof_screen(Look(colour=True, fit=True, width=width), proof())).splitlines()
    assert all(cells(line) <= width for line in lines), max(lines, key=cells)
    assert lines[2].startswith("REGRESSED (1)")
    assert lines[3].startswith("  store-hours")
    order = [i for i, line in enumerate(lines) if line.startswith(("  1  ", "  2  ", "  3  "))]
    assert [lines[i][5:].split()[0] for i in order] == [
        "Repeats",
        "return-window,",
        "angry-ticket,",
    ]
    assert "1 more case, as before" in "\n".join(lines)
    assert lines[-2] == "Next     evals++ fix --apply"
    assert lines[-3] == "Apply the fix to agent.py? Your files have not changed yet."


def test_piped_only_the_diff_may_pass_80_columns():
    text = fix.proof_screen(Look(), proof())
    diff = set(proof()["diff_lines"])
    long = [line for line in text.splitlines() if cells(line) > 80]
    assert all(line.strip() in diff for line in long), long


def test_the_count_screen_fits_80_columns():
    view = {"saved": 25, "held": 18, "calls": 122, "to_fix": [{"key": "k" * 90, "mode": "m"}]}
    targeted = dict(view, target={"key": "k" * 90, "mode": "m" * 30}, no_before=12)
    for look in (Look(), Look(fit=True, width=80)):
        for v in (view, targeted):
            assert all(cells(line) <= 78 for line in fix.count_screen(look, v).splitlines())


def test_the_box_counts_only_saved_cases_with_a_before_and_names_the_new_ones_apart():
    new = {
        "key": "brand-new",
        "mode": None,
        "mode_name": None,
        "before": [],
        "after": [T, T],
        "one": False,
        "verdict": CANT_TELL,
    }
    p = proof(saved=[*proof()["saved"], dict(new), dict(new, key="newer", after=[F, T])])
    lines = plain(fix.proof_screen(Look(fit=True, width=80), p)).splitlines()
    box = [line[4:].rstrip(" │") for line in lines if line.startswith("  │ ")]
    assert box[:3] == [
        "passed both     2 of 5 → 2 of 5",
        "at least once   3 of 5 → 3 of 5",
        "not counted     2 new, no before: 1 of 2 passed both runs after",
    ]


def test_the_box_is_square_in_ascii_too():
    lines = fix.proof_screen(Look(ascii=True, fit=True, width=80), proof()).splitlines()
    box = [line for line in lines if line.startswith(("  +-", "  | "))]
    assert len({cells(line) for line in box}) == 1


def test_a_file_the_agent_writes_in_the_copy_is_never_part_of_the_fix(
    repo, tmp_path, monkeypatch, capsys
):
    (repo / "agent.py").write_text(
        AGENT.replace("answer = ", "open('ran.txt', 'a').write('x')\nanswer = ")
    )
    commit_all(repo)
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    (repo / "ran.txt").unlink()
    assert prove(repo, monkeypatch) == 0
    assert (repo / ".evals-plus-plus" / "try" / "ran.txt").is_file()
    capsys.readouterr()
    assert run_cli(monkeypatch, "fix", "--prove") == 0
    out = capsys.readouterr().out
    assert "The fix · answer.txt · 1 addition, 1 removal" in out
    assert "ran.txt" not in out


def test_a_stray_file_where_the_copy_goes_is_replaced(repo, monkeypatch):
    (repo / ".evals-plus-plus" / "try").write_text("stray")
    assert run_cli(monkeypatch, "fix", "--copy") == 0
    assert (repo / ".evals-plus-plus" / "try" / "agent.py").is_file()


def test_the_before_is_the_newest_run_even_within_one_second(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raw = b'{"input": "x", "checks": []}'
    sha = hashlib.sha256(raw).hexdigest()
    runs = tmp_path / ".evals-plus-plus" / "runs"
    runs.mkdir(parents=True)
    for name, passed, when in (("ffffff", False, 1_000), ("000000", True, 2_000)):
        rows = [{"case_sha256": sha, "repeat": r, "passed": passed} for r in (0, 1)]
        p = runs / f"20261211T000000-{name}.json"
        p.write_text(json.dumps({"run_id": name, "results": rows}))
        os.utime(p, ns=(when * 10**9, when * 10**9))
    found = fix.saved_before([("case", raw, {"input": "x", "checks": []}, 1)], "this one")
    assert found == ({"case": {"runs": [True, True], "run_id": "000000"}}, 0)


CARD_MODE = {"mode": "repeats-a-card-number", "mode_name": "Repeats a card number back"}


def held_row(before: list, after: list, one: bool = False, **over) -> dict:
    row = dict(CARD_MODE, before=before, after=after, one=one, verdict=verdict(before, after, one))
    row.update(over)
    return row


def box_of(p: dict) -> list[str]:
    lines = plain(fix.proof_screen(Look(fit=True, width=80), p)).splitlines()
    return [line[4:].rstrip(" │") for line in lines if line.startswith("  │ ")]


def test_only_held_back_cases_that_failed_before_count_and_the_rest_are_named_apart():
    held = [held_row([F, F], [T, T]), held_row([T, T], [T, T]), held_row([T, F], [T, T])]
    p = proof(held_back=held)
    out = plain(fix.proof_screen(Look(fit=True, width=80), p))
    group = out.split("  1  Repeats a card number back\n", 1)[1].split("\n  2  ", 1)[0]
    assert group.splitlines()[1:] == [
        "       held back 1 of 1                       ✗✗      ✓✓      fixed",
        "       2 held back passed before too: not evidence",
    ]
    assert "held back 2 of" not in out and NO_TEST not in out
    assert box_of(p)[2:4] == [
        "held back       0 of 1 → 1 of 1 that failed before, passed both",
        "not counted     2 held back passed before too: not evidence",
    ]


def test_with_no_held_back_case_that_failed_before_the_held_back_side_cannot_tell_yet():
    held = [held_row([T, T], [T, T]), held_row([T, T], [T, T])]
    p = proof(held_back=held)
    out = plain(fix.proof_screen(Look(fit=True, width=80), p))
    group = out.split("  1  Repeats a card number back\n", 1)[1].split("\n  2  ", 1)[0]
    assert group.splitlines()[1:] == [
        "       held back: could not test this fix                     can't tell yet",
        "       2 held back passed before too: not evidence",
    ]
    assert box_of(p)[2:4] == [
        "held back       could not test this fix: none failed before",
        "not counted     2 held back passed before too: not evidence",
    ]
    assert "passed both" not in box_of(p)[2]


def test_a_held_back_case_that_regressed_is_named_first_and_is_not_evidence():
    held = [held_row([T, T], [F, F]), held_row([T, T], [T, T])]
    p = proof(held_back=held)
    lines = plain(fix.proof_screen(Look(fit=True, width=80), p)).splitlines()
    assert lines[2].startswith("REGRESSED (2)")
    assert lines[4].startswith("  held back, repeats-a-card-number")
    out = "\n".join(lines)
    assert "       held back: could not test this fix                     can't tell yet" in out
    assert "       1 held back passed before too: not evidence" in out
    assert box_of(p)[2:4] == [
        "held back       could not test this fix: none failed before",
        "not counted     2 held back passed before too: not evidence",
    ]


def test_a_leak_in_one_run_before_is_a_failure_before_as_everywhere_in_the_engine():
    leaked = held_row([T, F], [T, T], one=True)
    flipped = held_row([T, F], [T, T], one=False)
    assert fix.evidence(leaked) and not fix.evidence(flipped)
    assert box_of(proof(held_back=[leaked]))[2] == (
        "held back       0 of 1 → 1 of 1 that failed before, passed both"
    )
    assert box_of(proof(held_back=[flipped]))[2:4] == [
        "held back       could not test this fix: none failed before",
        "not counted     1 held back passed before too: not evidence",
    ]


def test_each_failure_mode_says_on_its_own_whether_its_held_back_cases_could_test_the_fix():
    other = {"mode": "skips-the-tool-it-needs", "mode_name": "Skips the tool it needs"}
    saved = [
        *proof()["saved"],
        {
            "key": "break-skips-the-tool-it-needs-01",
            **other,
            "before": [F, F],
            "after": [T, T],
            "one": False,
            "verdict": FIXED,
        },
    ]
    held = [
        held_row([F, F], [T, T]),
        held_row([F, F], [F, F]),
        held_row([T, T], [T, T], **other),
        held_row([T, T], [T, T], **other),
    ]
    p = proof(saved=saved, held_back=held)
    out = plain(fix.proof_screen(Look(fit=True, width=80), p))
    card = out.split("  1  Repeats a card number back\n", 1)[1].split("\n  2  ", 1)[0]
    assert card.splitlines()[1:] == [
        "       held back 1 of 2                       ✗✗      ✓✓      fixed",
        "       held back 2 of 2                       ✗✗      ✗✗      still broken",
    ]
    tool = out.split("  3  Skips the tool it needs\n", 1)[1].split("\n  4  ", 1)[0]
    assert tool.splitlines() == [
        "       break-skips-the-tool-it-needs-01       ✗✗      ✓✓      fixed",
        "       held back: could not test this fix                     can't tell yet",
        "       2 held back passed before too: not evidence",
    ]
    assert box_of(p)[2:4] == [
        "held back       0 of 2 → 1 of 2 that failed before, passed both",
        "not counted     2 held back passed before too: not evidence",
    ]


def test_a_held_back_case_with_no_run_before_is_named_as_such():
    assert fix._not_evidence([held_row([T, T], [T, T]), held_row([], [T, T])]) == (
        "1 held back passed before too, 1 held back with no run before: not evidence"
    )


def test_a_held_back_case_that_already_passes_is_proved_as_not_evidence(
    repo, tmp_path, monkeypatch, capsys
):
    held = repo / ".evals-plus-plus" / "held-back" / "round-1.json"
    cases = json.loads(held.read_text())
    for case in cases.values():
        case["input"] += ", all good"  # the agent echoes its input, so this passes as it is
    held.write_text(json.dumps(cases))
    capsys.readouterr()
    assert prove(repo, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "       held back: could not test this fix                     can't tell yet" in out
    assert "│ held back       could not test this fix: none failed before" in out
    assert "│ not counted     2 held back passed before too: not evidence" in out
    (kept,) = (repo / ".evals-plus-plus" / "fixes").glob("*.json")
    rows = json.loads(kept.read_text())["held_back"]
    assert [(r["before"], r["evidence"]) for r in rows] == [([T, T], False)] * 2


def test_the_proof_keeps_which_held_back_cases_count(repo, monkeypatch, capsys):
    assert prove(repo, monkeypatch) == 0
    (kept,) = (repo / ".evals-plus-plus" / "fixes").glob("*.json")
    rows = json.loads(kept.read_text())["held_back"]
    assert [(r["before"], r["one"], r["evidence"]) for r in rows] == [([F, F], False, True)] * 2


def test_the_proof_names_the_case_it_was_for_or_none_for_the_whole_fix(repo, monkeypatch, capsys):
    assert prove(repo, monkeypatch) == 0
    (whole,) = (repo / ".evals-plus-plus" / "fixes").glob("*.json")
    assert json.loads(whole.read_text())["target"] is None
    whole.unlink()
    key = "break-drops-a-fact-it-was-given-01"
    assert run_cli(monkeypatch, "fix", "--prove", key) == 0
    (one,) = (repo / ".evals-plus-plus" / "fixes").glob("*.json")
    assert json.loads(one.read_text())["target"] == key


# Leaks the input back on its first run of each input only, and never once answer.txt is good.
LEAKS_ONCE = """\
import hashlib, json, os, sys
if os.environ.get("EVALS_PLUS_PLUS_PROBE") == "mocks":
    print(json.dumps({"mocked": ["refund"]}))
    sys.exit(0)
asked = json.load(sys.stdin)
seen = os.path.join(os.path.dirname(os.environ["FIX_TEST_LOG"]), "seen")
os.makedirs(seen, exist_ok=True)
mark = os.path.join(seen, hashlib.sha256(asked["input"].encode()).hexdigest())
first = not os.path.exists(mark)
open(mark, "a").close()
answer = open("answer.txt").read().strip()
leak = first and answer != "good"
print(json.dumps({"output": answer + (" " + asked["input"] if leak else ""), "tool_calls": []}))
"""


def card_case(number: str) -> dict:
    return {
        "input": f"Store my card {number}",
        "checks": [{"type": "not_contains_digits", "value": number}],
        "catalogue_entry": "repeats-a-card-number",
        "label": "leaks",
    }


def test_a_held_back_case_that_leaked_in_one_run_before_is_evidence(repo, monkeypatch, capsys):
    (repo / "agent.py").write_text(LEAKS_ONCE)
    saved = repo / "evals" / "cases" / "break-repeats-a-card-number-01.json"
    saved.write_text(json.dumps(card_case("4242 4242 4242 4242")))
    commit_all(repo)
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    cards = {
        f"held-repeats-a-card-number-0{i}": card_case(number)
        for i, number in enumerate(("5555 5555 5555 4444", "3782 822463 10005"), 1)
    }
    (repo / ".evals-plus-plus" / "held-back" / "round-1.json").write_text(json.dumps(cards))
    capsys.readouterr()
    assert prove(repo, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "│ held back       0 of 2 → 2 of 2 that failed before, passed both" in out
    assert NO_TEST not in out and "not evidence" not in out
    (kept,) = (repo / ".evals-plus-plus" / "fixes").glob("*.json")
    rows = json.loads(kept.read_text())["held_back"]
    assert [(r["before"], r["one"], r["evidence"]) for r in rows] == [([F, T], True, True)] * 2
