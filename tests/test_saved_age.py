"""Is the saved eval coverage out of date? `changed.fingerprint` names the agent files as they
are, and `coverage.saved_age` compares a saved block with a checkout that may hold no run and no
history."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from evals_plus_plus import changed, coverage
from evals_plus_plus.changed import fingerprint, since
from evals_plus_plus.coverage import saved_age
from test_canvas import make_folder
from test_changed import (
    _own_git,  # noqa: F401
    commit,
    config,
    copy_of,  # noqa: F401
    git,
    make_repo,
    put,
    submodule,
)
from test_coverage import THEIR_TEST
from test_coverage_badge import AGENT, READS, case, pipe
from test_engine import run_cli

HEX = re.compile("[0-9a-f]{64}")
CHANGED = "the agent files changed since the runs behind it"


@pytest.fixture
def repo(tmp_path, copy_of) -> Path:  # noqa: F811
    return copy_of(make_repo, tmp_path)


@pytest.fixture
def shop(tmp_path, monkeypatch) -> Path:
    """A committed agent on `main` whose two cases reach its reply and its one tool."""
    cases = {"a": case("hello"), "b": case("a refund please")}
    command = [sys.executable, "agent.py"]
    folder = make_folder(tmp_path, {"refund": READS}, cases, command=command)
    git(folder, "init", "--quiet", "--initial-branch", "main")
    commit(folder, **{"agent.py": AGENT})
    monkeypatch.chdir(folder)
    return folder


def save(monkeypatch, capsys, *runs: str) -> dict:
    """Run, save the report, and give the block it saved."""
    assert run_cli(monkeypatch, *(runs or ("run",))) == 0
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    return block_in(Path("."))


def block_in(folder: Path) -> dict:
    return json.loads((folder / "evals" / "canvas.json").read_text())["coverage"]


# ----- what a run says its files were -----------------------------------------------------------


def screens_say(monkeypatch, capsys) -> str:
    """`evals++ coverage` and the scorecard, one after the other, on one line."""
    for command in ("coverage", "report"):
        assert run_cli(monkeypatch, command) == 0
    return " ".join(capsys.readouterr().out.split())


def test_after_a_first_run_with_nothing_committed_no_figure_is_out_of_date(
    tmp_path, monkeypatch, capsys
):
    command = [sys.executable, "agent.py"]
    folder = make_folder(tmp_path, {"refund": READS}, {"a": case("a refund")}, command=command)
    put(folder, "agent.py", AGENT)
    git(folder, "init", "--quiet", "--initial-branch", "main")
    commit(folder)
    # What a first round leaves: the config is new, and in no commit.
    git(folder, "rm", "--quiet", "--cached", "evals-plus-plus.json")
    git(folder, "commit", "--quiet", "--amend", "-m", "x")
    monkeypatch.chdir(folder)

    block = save(monkeypatch, capsys)

    assert (block["out_of_date"], block["out_of_date_why"]) == (False, "")
    assert saved_age(folder, block) == (False, "")
    assert "ut of date" not in screens_say(monkeypatch, capsys)
    assert "out of date" not in Path("evals/coverage.svg").read_text()
    assert "out of date" not in Path("evals/report.html").read_text().lower()
    commit(folder)
    assert saved_age(folder, block_in(folder)) == (False, "")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "--quiet", "--depth", "1", folder.as_uri(), str(clone))
    assert not (clone / ".evals-plus-plus").exists()
    assert saved_age(clone, block_in(clone)) == (False, "")
    put(clone, "agent.py", AGENT + "# edited\n")
    assert saved_age(clone, block_in(clone)) == (True, CHANGED)


def test_an_edit_in_no_commit_is_out_of_date_until_every_case_runs_or_it_is_undone(
    shop, monkeypatch, capsys
):
    assert save(monkeypatch, capsys)["out_of_date"] is False
    put(shop, "agent.py", AGENT + "# edited\n")
    assert f"Out of date: 1 agent file {CHANGED.split('files ')[1]}." in screens_say(
        monkeypatch, capsys
    )
    put(shop, "agent.py", AGENT)
    assert "Out of date" not in screens_say(monkeypatch, capsys)

    put(shop, "agent.py", AGENT + "# edited\n")
    assert save(monkeypatch, capsys)["out_of_date"] is False
    assert "Out of date" not in screens_say(monkeypatch, capsys)
    # Undone after that run, the agent is not the one the newest runs behind the figure ran.
    put(shop, "agent.py", AGENT)
    assert f"Out of date: {CHANGED}." in screens_say(monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    assert saved_age(shop, block_in(shop)) == (True, CHANGED)


def test_one_run_behind_the_figure_with_no_proof_is_enough_and_the_line_says_what_ends_it(
    shop, monkeypatch, capsys
):
    save(monkeypatch, capsys)
    path = next((shop / ".evals-plus-plus" / "runs").glob("*.json"))
    old = json.loads(path.read_text())
    # As 0.3.0 wrote it.
    path.write_text(json.dumps({k: v for k, v in old.items() if k != "agent_files"}))
    said = screens_say(monkeypatch, capsys)
    assert said.count("in the runs behind it. Run every case again.") == 2
    assert run_cli(monkeypatch, "run") == 0
    assert "Out of date" not in screens_say(monkeypatch, capsys)


def test_no_line_asks_for_a_run_that_would_change_nothing(shop, monkeypatch, capsys):
    # The files of now cannot be told, so another run would prove as little as this one.
    put(shop, "agent-build.py", AGENT)
    put(shop, ".gitignore", "agent-build.py\n")
    text = (shop / "evals-plus-plus.json").read_text().replace("agent.py", "agent-build.py")
    put(shop, "evals-plus-plus.json", text)
    commit(shop)
    block = save(monkeypatch, capsys)
    assert block["out_of_date_why"] == "git cannot show what the agent's files are"
    assert "Run every case" not in screens_say(monkeypatch, capsys)


# ----- a checkout with no history and no runs -------------------------------------------------


def test_a_squash_merge_and_a_shallow_clone_are_up_to_date_until_the_agent_is_edited(
    shop, tmp_path, monkeypatch, capsys
):
    git(shop, "switch", "--quiet", "--create", "better-agent")
    branch = commit(shop, **{"agent.py": AGENT + "# better\n"})
    block = save(monkeypatch, capsys)
    assert (block["out_of_date"], block["percent"]) == (False, 100)
    assert HEX.fullmatch(block["fingerprint"])
    commit(shop)
    # What a host does on "squash and merge", with a commit of someone else's on main before it.
    git(shop, "switch", "--quiet", "main")
    commit(shop, **{"README.md": "about\n"})
    git(shop, "merge", "--quiet", "--squash", "better-agent")
    commit(shop)
    git(shop, "branch", "--quiet", "-D", "better-agent")

    clone = tmp_path / "ci"
    git(tmp_path, "clone", "--quiet", "--depth", "1", f"file://{shop}", str(clone))
    assert git(clone, "rev-list", "--count", "HEAD") == "1"
    assert since(branch, clone).changed is None, "the commit it ran on is not in the clone"
    assert not (clone / ".evals-plus-plus" / "runs").exists()
    assert block_in(clone) == block
    assert saved_age(clone, block_in(clone)) == (False, "")

    (clone / "agent.py").write_text(AGENT + "# worse\n")
    assert saved_age(clone, block_in(clone)) == (True, CHANGED)
    commit(clone)
    assert saved_age(clone, block_in(clone)) == (True, CHANGED)


def test_the_agents_commit_after_the_run_is_out_of_date_though_the_report_came_later(
    shop, monkeypatch, capsys
):
    # The report's own build is the new commit, and the runs are not.
    assert run_cli(monkeypatch, "run") == 0
    commit(shop, **{"agent.py": AGENT + "# later\n"})
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    block = block_in(shop)
    why = "1 agent file changed since the runs behind it"
    assert (block["fingerprint"], block["out_of_date"], block["out_of_date_why"]) == (
        None,
        True,
        why,
    )
    # It stays so until the next write, even with the old agent back.
    commit(shop, **{"agent.py": AGENT})
    assert saved_age(shop, block) == (True, why)
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert saved_age(shop, block_in(shop)) == (False, "")


def test_a_case_that_is_gone_is_out_of_date_and_a_new_or_an_edited_one_is_not(
    shop, monkeypatch, capsys
):
    block = save(monkeypatch, capsys)
    cases = shop / "evals" / "cases"
    (cases / "new.json").write_text(json.dumps(case("hi")))
    assert saved_age(shop, block) == (False, "")
    # An edited case counts as it did until every case runs again, so the figure still stands.
    (cases / "b.json").write_text(json.dumps(case("another refund please")))
    assert saved_age(shop, block) == (False, "")
    assert run_cli(monkeypatch, "coverage", "--json") == 0
    assert json.loads(capsys.readouterr().out)["coverage"]["percent"] == 100
    (cases / "b.json").unlink()
    assert saved_age(shop, block) == (True, "1 saved case it counts is gone")
    (cases / "a.json").rename(cases / "c.json")
    assert saved_age(shop, block) == (True, "2 saved cases it counts are gone")


def test_a_step_only_their_own_test_reached_is_out_of_date_once_no_test_names_it(
    tmp_path, monkeypatch, capsys
):
    tools = {"refund": READS, "send_email": READS}
    folder = make_folder(
        tmp_path, tools, {"a": case("hello")}, command=[sys.executable, "agent.py"]
    )
    git(folder, "init", "--quiet")
    commit(folder, **{"agent.py": AGENT, "tests/test_agent.py": THEIR_TEST})
    monkeypatch.chdir(folder)
    block = save(monkeypatch, capsys)
    assert (block["percent"], block["out_of_date"]) == (66, False)
    commit(folder)
    clone = tmp_path / "ci"
    git(tmp_path, "clone", "--quiet", "--depth", "1", f"file://{folder}", str(clone))
    assert saved_age(clone, block_in(clone)) == (False, "")

    # Another test that names the tool will do; none will not.
    (clone / "tests" / "test_agent.py").rename(clone / "tests" / "test_other.py")
    assert saved_age(clone, block_in(clone)) == (False, "")
    (clone / "tests" / "test_other.py").unlink()
    why = "1 step it counts is no longer named in your tests"
    assert saved_age(clone, block_in(clone)) == (True, why)

    git(folder, "rm", "--quiet", "tests/test_agent.py")
    commit(folder)
    assert saved_age(folder, block) == (True, why)
    assert run_cli(monkeypatch, "report", "--write") == 0
    new = block_in(folder)
    assert (new["percent"], new["out_of_date"]) == (33, False)


def test_a_step_a_saved_case_reached_too_does_not_need_their_test(shop, monkeypatch, capsys):
    commit(shop, **{"tests/test_agent.py": THEIR_TEST})
    block = save(monkeypatch, capsys)
    assert block["by_step"][1]["sources"] == ["evals++", "your tests"]
    (shop / "tests" / "test_agent.py").unlink()
    assert saved_age(shop, block) == (False, "")


# ----- a block from anyone ---------------------------------------------------------------------

PLANTED = "PLANTED --upload-pack=touch\n::error::x"
BLOCK = {
    "state": "measured",
    "percent": 100,
    "by_step": [{"name": "reply", "case_names": ["a"], "sources": ["evals++"]}],
    "fingerprint": "0" * 64,
    "out_of_date": False,
    "out_of_date_why": "",
}


SHAS = [None, 1, "", PLANTED, "0" * 63, "0" * 64 + "\n", "G" * 64, "A" * 64, ["0" * 64]]
STEP = {"name": PLANTED, "case_names": ["gone"], "sources": ["evals++"]}
NAMES = [None, PLANTED, [1], [["a"]], ["a", PLANTED, "../../secret"]]
WHYS = [None, 1, [PLANTED], PLANTED, f"1 agent file changed since the runs behind it\n{PLANTED}"]
WRONG = [
    *([key] for key in ("fingerprint", "out_of_date", "by_step")),
    *({"fingerprint": v} for v in SHAS),
    *({"out_of_date": v} for v in (None, 0, "", "false", [], {})),
    *({"by_step": v} for v in (None, {}, PLANTED, [None], [[]], [{}])),
    *({"by_step": [{**STEP, key: v}]} for v in NAMES for key in ("case_names", "sources")),
    *({"by_step": [{**STEP, "name": v}]} for v in (None, 1, ["reply"])),
    *({"by_step": [{k: v for k, v in STEP.items() if k != key}]} for key in STEP),
    *({"out_of_date": True, "out_of_date_why": v} for v in WHYS),
    {"state": "not tested yet"},
    {"state": ["not tested yet"], "percent": None, "fingerprint": None},
]
BLOCKS = [None, [], PLANTED, 7, {}]
BLOCKS += [
    {**BLOCK, **w} if isinstance(w, dict) else {k: v for k, v in BLOCK.items() if k not in w}
    for w in WRONG
]


@pytest.mark.parametrize("block", BLOCKS)
def test_a_block_with_anything_wrong_is_out_of_date_with_a_reason_of_ours(shop, monkeypatch, block):
    asked = []
    real = changed._git
    monkeypatch.setattr(
        changed, "_git", lambda args, *a, **k: asked.append(args) or real(args, *a, **k)
    )
    old, why = saved_age(shop, block)
    assert old is True and why and "\n" not in why
    assert "PLANTED" not in why and "secret" not in why
    assert "PLANTED" not in repr(asked) and "0" * 63 not in repr(asked)


def test_what_the_engine_itself_said_is_repeated():
    for why in (
        coverage._UNSHOWN,
        coverage._NO_FILES,
        "12 agent files changed since the runs behind it",
    ):
        block = {**BLOCK, "out_of_date": True, "out_of_date_why": why}
        assert saved_age(Path("nowhere"), block) == (True, why)


def test_not_tested_yet_is_never_out_of_date(tmp_path):
    assert saved_age(tmp_path, {"state": "not tested yet", "percent": None}) == (False, "")


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", '{"agent": {"command": ["a\\u0000b/c"], "tools": {}}}',
     '{"agent": {"command": ["cat", "/x\\u0000/y"], "tools": {}}}', "[" * 100_000, None],
)  # fmt: skip
def test_a_config_that_cannot_be_read_or_names_no_path_is_a_reason_not_an_error(shop, text):
    if text is None:
        (shop / "evals-plus-plus.json").unlink()
    else:
        (shop / "evals-plus-plus.json").write_text(text)
    old, why = saved_age(shop, BLOCK)
    assert old is True and why


PIPE = """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from evals_plus_plus.coverage import saved_age
print(saved_age(Path("."), %r))
"""


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no pipes here")
@pytest.mark.parametrize("linked", [False, True])
def test_a_config_that_is_a_pipe_is_a_reason_and_no_wait(shop, tmp_path, linked):
    # In a process of its own, as a read that waits for ever cannot be stopped from here.
    place = shop / "evals-plus-plus.json"
    place.unlink()
    pipe(place, linked)
    engine = str(Path(coverage.__file__).parents[1])
    command = [sys.executable, "-c", PIPE % BLOCK, engine]
    done = subprocess.run(command, cwd=shop, capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "(True, 'evals-plus-plus.json cannot be read')", done.stderr


def test_a_reason_that_quotes_the_config_is_one_line(shop):
    config(shop, watch=["no\n::error::such\x1b[31m"])
    old, why = saved_age(shop, BLOCK)
    assert old is True and "::error::such" in why
    assert why.isprintable()


# ----- the fingerprint -------------------------------------------------------------------------


def same(repo: Path) -> str:
    said, why = fingerprint(repo)
    assert HEX.fullmatch(said) and why == ""
    return said


def test_only_the_agents_files_change_it_wherever_the_change_is_kept(repo):
    before = same(repo)
    for name in ("README.md", "tests/test_agent.py", "evals/cases/a.json", ".github/x.yml"):
        put(repo, name, "other\n")
        assert same(repo) == before, name
    commit(repo)
    assert same(repo) == before
    seen = {before}
    put(repo, "agent.py", "edit\n")
    unstaged = same(repo)
    git(repo, "add", "agent.py")
    assert same(repo) == unstaged
    commit(repo)
    assert same(repo) == unstaged
    seen.add(unstaged)
    (repo / "agent.py").chmod(0o755)
    seen.add(same(repo))
    put(repo, "helper.py")
    new = same(repo)
    seen.add(new)
    commit(repo)
    assert same(repo) == new
    git(repo, "mv", "helper.py", "other.py")
    seen.add(same(repo))
    (repo / "prompts" / "refund.md").unlink()
    seen.add(same(repo))
    config(repo, [sys.executable, "agent.py", "--fast"])
    seen.add(same(repo))
    assert len(seen) == 7


def test_the_first_files_back_on_disk_give_the_first_one_again(repo):
    before = same(repo)
    commit(repo, **{"agent.py": "edit\n"})
    assert same(repo) != before
    # The index and the commit hold the edit; the files alone decide.
    put(repo, "agent.py")
    assert same(repo) == before


def test_a_repo_with_no_commit_has_one_as_the_files_alone_decide(repo, tmp_path):
    before = same(repo)
    git(repo, "update-ref", "-d", "HEAD")
    assert same(repo) == before


def test_a_link_counts_by_where_it_points(repo):
    put(repo, "one.txt", "x\n")
    put(repo, "two.txt", "x\n")
    (repo / "prompt.txt").symlink_to("one.txt")
    unstaged = same(repo)
    commit(repo)
    assert same(repo) == unstaged
    (repo / "prompt.txt").unlink()
    (repo / "prompt.txt").symlink_to("two.txt")
    moved = same(repo)
    assert moved != unstaged
    commit(repo)
    assert same(repo) == moved


def test_a_submodule_counts_by_its_commit_and_one_with_changes_of_its_own_cannot_tell(
    repo, tmp_path
):
    submodule(repo, "kit", **{"tool.py": "x\n"})
    commit(repo)
    before = same(repo)
    put(repo, "kit/tool.py", "edit\n")
    said, why = fingerprint(repo)
    assert said == "" and "the submodule kit holds changes of its own" in why
    commit(repo / "kit")
    moved = same(repo)
    assert moved != before
    commit(repo)
    assert same(repo) == moved


def test_the_reports_own_files_never_change_it_though_the_command_names_evals(
    shop, monkeypatch, capsys
):
    # The block that holds the fingerprint is in evals/, so it must not be part of it.
    (shop / "evals" / "target.py").write_text(AGENT)
    config(shop, [sys.executable, "evals/target.py"])
    cfg = json.loads((shop / "evals-plus-plus.json").read_text())
    cfg["agent"]["tools"] = {"refund": READS}
    (shop / "evals-plus-plus.json").write_text(json.dumps(cfg))
    commit(shop)
    before = same(shop)
    block = save(monkeypatch, capsys)
    assert (block["fingerprint"], block["out_of_date"]) == (before, False)
    commit(shop)
    assert saved_age(shop, block_in(shop)) == (False, "")
    (shop / "evals" / "target.py").write_text(AGENT + "# edit\n")
    assert saved_age(shop, block_in(shop)) == (True, CHANGED)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no pipes here")
@pytest.mark.parametrize("linked", [False, True])
def test_a_pipe_in_place_of_a_file_of_ours_that_counts_is_never_read(
    shop, linked, monkeypatch, capsys
):
    # Kept in evals/, the agent counts what is there, but for the report's own files.
    (shop / "evals" / "target.py").write_text(AGENT)
    cfg = json.loads((shop / "evals-plus-plus.json").read_text())
    cfg["agent"]["command"] = [sys.executable, "evals/target.py"]
    (shop / "evals-plus-plus.json").write_text(json.dumps(cfg))
    save(monkeypatch, capsys)
    commit(shop)
    place = shop / "evals" / "canvas.json"
    place.unlink()
    pipe(place, linked)
    code = "import sys; from evals_plus_plus.cli import main; sys.exit(main())"
    env = dict(os.environ, PYTHONPATH=str(Path(coverage.__file__).parents[1]))
    for args in ("changed --base HEAD", "coverage --json"):
        command = [sys.executable, "-c", code, *args.split()]
        done = subprocess.run(
            command, cwd=shop, env=env, capture_output=True, text=True, timeout=30
        )
        assert done.returncode == 0, done.stderr


def test_it_is_empty_with_the_reason_whenever_a_comparison_cannot_tell(repo, tmp_path):
    head = git(repo, "rev-parse", "HEAD")
    outside = tmp_path / "outside.txt"
    outside.write_text("x\n")
    for command in (["cat", str(outside)], ["sh", "-c", "cat $PROMPT"], ["sh", "-c", "eval x"]):
        config(repo, command)
        commit(repo)
        head = git(repo, "rev-parse", "HEAD")
        diff = since(head, repo)
        assert diff.changed is None
        assert fingerprint(repo) == ("", diff.why)
    config(repo, watch=["no-such-file.py"])
    commit(repo)
    assert fingerprint(repo) == ("", since(git(repo, "rev-parse", "HEAD"), repo).why)
    config(repo)
    commit(repo)
    git(repo, "update-index", "--assume-unchanged", "agent.py")
    assert fingerprint(repo)[0] == "" and "overlook" in fingerprint(repo)[1]
    plain = make_folder(tmp_path, {}, {"a": {}})
    assert fingerprint(plain) == ("", "this folder is not in a git repo")


def test_names_git_would_quote_and_many_new_files_are_hashed_as_git_does(repo):
    for name in (
        '"quoted".py',
        "two\nlines.py",
        "é.py",
        "a b.py",
        *(f"n{i}.py" for i in range(40)),
    ):
        put(repo, name, name)
    (repo / "agent.py").touch()
    before = same(repo)
    commit(repo)
    assert same(repo) == before


def test_it_writes_nothing_to_the_repo(repo):
    put(repo, "agent.py", "edit\n")
    put(repo, "new.py", "new\n")
    before = {p: p.stat().st_mtime_ns for p in repo.rglob("*") if p.is_file()}
    same(repo)
    assert {p: p.stat().st_mtime_ns for p in repo.rglob("*") if p.is_file()} == before


def test_an_agent_in_a_folder_of_a_larger_repo_counts_the_whole_repo(repo, tmp_path):
    big = tmp_path / "big"
    big.mkdir()
    git(big, "init", "--quiet")
    os.rename(repo, big / "agent")
    shutil.rmtree(big / "agent" / ".git")
    commit(big, **{"shared.py": "x\n"})
    before = same(big / "agent")
    put(big, "shared.py", "edit\n")
    assert same(big / "agent") != before
