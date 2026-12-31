"""`evals++ report --write` and `--commit`: the five files in evals/, then the report branch."""

from __future__ import annotations

import errno
import json
import os
import stat
import tempfile
from pathlib import Path

import pytest

from evals_plus_plus import gitreport, report, save, screens
from evals_plus_plus.save import ENTRY, OWN_ENTRY, RAW
from test_engine import run_cli, seeded_sample
from test_gitreport import EMAIL, NAME, git, no_machine_git, status  # noqa: F401

FIVE = ["canvas.json", "report.html", "badge.svg", "coverage.svg", ENTRY]


def sample_repo(tmp_path: Path, monkeypatch, capsys, runs: int = 1, commit: bool = True) -> Path:
    """The seeded sample in a git repo with one commit, run `runs` times."""
    work = seeded_sample(tmp_path, monkeypatch)
    if commit:
        git(work, "init", "-q")
        git(work, "config", "user.name", NAME)
        git(work, "config", "user.email", EMAIL)
        git(work, "add", "-A")
        git(work, "commit", "-qm", "first")
    for _ in range(runs):
        assert run_cli(monkeypatch, "run") == 1
    capsys.readouterr()
    return work


def files_in(folder: Path) -> dict:
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


def test_write_saves_the_five_files_from_one_canvas(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", "--write") == 0
    out = capsys.readouterr()
    assert out.err == ""
    evals = work / "evals"
    assert sorted(files_in(evals)) == sorted(FIVE)
    canvas = json.loads((evals / "canvas.json").read_text())
    assert (canvas["tool"], canvas["schema"]) == ("evals-plus-plus", 2)
    assert (evals / "report.html").read_text() == report.html_report(canvas)
    assert (evals / "badge.svg").read_text() == report.badge_svg(canvas)
    assert (evals / "coverage.svg").read_text() == report.coverage_svg(canvas)
    assert (evals / ENTRY).read_text() == report.entry_file(canvas)
    assert (evals / ENTRY).read_text().splitlines()[0] == report.MARKER


def test_write_prints_the_scorecard_what_it_saved_and_the_readme_line(
    tmp_path, monkeypatch, capsys
):
    sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report") == 0
    shown = capsys.readouterr().out
    assert run_cli(monkeypatch, "report", "--write") == 0
    out = capsys.readouterr().out
    canvas = shown.rstrip("\n")[: -len(screens.SENT_NOTHING)].rstrip("\n")
    assert out.startswith(canvas + "\n\nSaved in evals/ · 5 files\n")
    for name in FIVE:
        assert f"\n  {name}   " in out or f"\n  {name}    " in out, name
    assert RAW in out
    assert (
        "\nFor your README:  ![evals++ passed both runs](evals/badge.svg)\n"
        "                  ![eval coverage](evals/coverage.svg)\n"
    ) in out
    assert out.endswith("\n\nEvals++ sent nothing.\n")
    assert out.count(screens.SENT_NOTHING) == 1
    assert "evals-plus-plus/report" not in out


def strings(value: object) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return [value] if isinstance(value, str) else []


def test_no_answer_input_or_seen_text_reaches_evals(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys, runs=2)
    assert run_cli(monkeypatch, "report", "--write") == 0
    secret = set()
    for path in (work / ".evals-plus-plus" / "runs").glob("*.json"):
        for row in json.loads(path.read_text())["results"]:
            secret.add(row["output"])
            secret.update(c["seen"] for c in row["checks"] if c.get("seen"))
            secret.update(strings([c.get("args") for c in row.get("tool_calls") or []]))
    for path in (work / "evals" / "cases").glob("*.json"):
        secret.add(json.loads(path.read_text())["input"])
    # Short words ("ok", a number) are in any page; what matters is the agent's own sentences.
    secret = {s for s in secret if isinstance(s, str) and len(s) >= 12}
    assert len(secret) >= 10
    for name in FIVE:
        text = (work / "evals" / name).read_text()
        for words in secret:
            assert words not in text, (name, words)
            assert json.dumps(words)[1:-1] not in text, (name, words)


def test_a_second_write_replaces_each_file_and_leaves_no_temp_file(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert run_cli(monkeypatch, "run") == 1
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    evals = work / "evals"
    assert sorted(p.name for p in evals.iterdir() if p.is_file()) == sorted(FIVE)
    assert json.loads((evals / "canvas.json").read_text())["agents"][0]["previous_run"]


def test_a_written_file_is_readable_by_others_as_any_repo_file(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    mask = os.umask(0o022)
    try:
        assert run_cli(monkeypatch, "report", "--write") == 0
    finally:
        os.umask(mask)
    for name in FIVE:
        assert stat.S_IMODE((work / "evals" / name).stat().st_mode) == 0o644, name


def test_someone_elses_agents_md_is_left_alone(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    theirs = b"# Our agents\n\nHand written.\n"
    (work / "evals" / ENTRY).write_bytes(theirs)
    assert run_cli(monkeypatch, "report", "--write") == 0
    out = capsys.readouterr().out
    assert (work / "evals" / ENTRY).read_bytes() == theirs
    mine = (work / "evals" / OWN_ENTRY).read_text()
    assert mine.splitlines()[0] == report.MARKER
    assert f"\n  {OWN_ENTRY}   the entry file; the {ENTRY} here is someone else's\n" in out


def test_an_agents_md_evals_plus_plus_wrote_is_rewritten(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    (work / "evals" / ENTRY).write_text(report.MARKER + "\nold\n")
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert "\nold\n" not in (work / "evals" / ENTRY).read_text()
    assert not (work / "evals" / OWN_ENTRY).exists()


THEIRS = {
    "canvas.json": b'{"tool": "another-eval-tool", "results": []}\n',
    "report.html": b"<!doctype html>\n<html><body>Our own report</body></html>\n",
    "badge.svg": b'<svg xmlns="http://www.w3.org/2000/svg"><text>ours</text></svg>\n',
    "coverage.svg": b'<svg xmlns="http://www.w3.org/2000/svg"><text>line coverage</text></svg>\n',
}


@pytest.mark.parametrize("flag", ["--write", "--commit"])
@pytest.mark.parametrize("name", sorted(THEIRS))
def test_someone_elses_report_canvas_or_badge_stops_the_save_untouched(
    tmp_path, monkeypatch, capsys, name, flag
):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    (work / "evals" / name).write_bytes(THEIRS[name])
    before = {p: p.read_bytes() for p in work.rglob("*") if p.is_file() and ".git" not in p.parts}
    assert run_cli(monkeypatch, "report", flag) == 2
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err == (
        f"✗ evals/{name} was not written by Evals++. It is left alone and nothing was saved: "
        "move or rename it, then save again.\n"
    )
    after = {p: p.read_bytes() for p in work.rglob("*") if p.is_file() and ".git" not in p.parts}
    assert after == before
    assert not git(work, "branch", "--list", gitreport.BRANCH).strip()


def test_one_line_names_every_file_that_is_not_evals_plus_plus_s(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    for name, data in THEIRS.items():
        (work / "evals" / name).write_bytes(data)
    assert run_cli(monkeypatch, "report", "--write") == 2
    assert capsys.readouterr().err == (
        "✗ evals/canvas.json, evals/report.html, evals/badge.svg and evals/coverage.svg were not "
        "written by Evals++. They are left alone and nothing was saved: move or rename them, "
        "then save again.\n"
    )
    assert {n: (work / "evals" / n).read_bytes() for n in THEIRS} == THEIRS
    assert not (work / "evals" / ENTRY).exists()


def test_a_report_canvas_and_badge_evals_plus_plus_wrote_are_rewritten(
    tmp_path, monkeypatch, capsys
):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", "--write") == 0
    evals = work / "evals"
    assert (evals / "report.html").read_text().splitlines()[1] == report.MARKER
    for badge in ("badge.svg", "coverage.svg"):
        assert (evals / badge).read_text().splitlines()[0] == report.MARKER
    assert save.theirs(evals) == []
    (evals / "canvas.json").write_text('{"tool": "evals-plus-plus", "schema": 1}\n')
    assert run_cli(monkeypatch, "run") == 1
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert json.loads((evals / "canvas.json").read_text())["schema"] == 2


def test_what_0_2_0_wrote_in_evals_never_stops_a_save(tmp_path, monkeypatch, capsys):
    # 0.2.0 wrote only cases and a wrapper in evals/, none of the report's names, so an
    # upgrade saves its first report beside them and leaves them as they were.
    work = sample_repo(tmp_path, monkeypatch, capsys)
    evals = work / "evals"
    (evals / "target.py").write_text("import sys\nprint(sys.stdin.read())\n")
    kept = {p: p.read_bytes() for p in evals.rglob("*") if p.is_file()}
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert {p: p.read_bytes() for p in kept} == kept
    assert sorted(files_in(evals)) == sorted([*FIVE, "target.py"])


def test_a_link_in_evals_is_never_written_through(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me\n")
    # Evals++ never writes a link, so a linked report.html is someone's own and stops the save.
    (work / "evals" / "report.html").symlink_to(outside)
    assert run_cli(monkeypatch, "report", "--write") == 2
    assert "✗ evals/report.html was not written by Evals++." in capsys.readouterr().err
    assert outside.read_text() == "keep me\n"
    assert (work / "evals" / "report.html").is_symlink()
    (work / "evals" / "report.html").unlink()
    # A linked AGENTS.md is someone's own setup, even when what it points at reads as ours.
    linked = tmp_path / "shared-agents.md"
    linked.write_text(report.MARKER + "\nshared\n")
    (work / "evals" / ENTRY).symlink_to(linked)
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert linked.read_text() == report.MARKER + "\nshared\n"
    assert (work / "evals" / ENTRY).is_symlink()
    assert (work / "evals" / OWN_ENTRY).read_text().startswith(report.MARKER)


@pytest.mark.parametrize("failure", ["folder", "disk"])
def test_a_write_that_fails_part_way_leaves_the_last_report_whole(
    tmp_path, monkeypatch, capsys, failure
):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    evals = work / "evals"
    assert run_cli(monkeypatch, "report", "--write") == 0
    assert run_cli(monkeypatch, "run") == 1
    capsys.readouterr()
    if failure == "folder":
        (evals / "report.html").unlink()
        (evals / "report.html").mkdir()
    else:
        real = tempfile.mkstemp

        def mkstemp(*args, **kwargs):
            if kwargs.get("prefix", "").startswith(".report.html."):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return real(*args, **kwargs)

        monkeypatch.setattr(save.tempfile, "mkstemp", mkstemp)
    before, names = files_in(evals), sorted(p.name for p in evals.iterdir())

    assert run_cli(monkeypatch, "report", "--write") == 2

    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "could not be written in evals/" in err, err
    assert files_in(evals) == before
    assert sorted(p.name for p in evals.iterdir()) == names


# What JSON.stringify prints for a string cut in the middle of an emoji: half a surrogate pair.
CUT_EMOJI_AGENT = r"""import json, os, sys
if os.environ.get("EVALS_PLUS_PLUS_PROBE") == "mocks":
    print(json.dumps({"mocked": ["refund"]}))
    sys.exit(0)
json.load(sys.stdin)
sys.stdout.write('{"output": "Sure \\ud83d", "tool_calls": []}\n')
"""


def test_an_answer_cut_mid_emoji_is_saved_with_a_question_mark(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    (work / "agent.py").write_text(CUT_EMOJI_AGENT)
    assert run_cli(monkeypatch, "run") == 1
    capsys.readouterr()

    assert run_cli(monkeypatch, "report", "--write") == 0

    out = capsys.readouterr()
    assert out.err == "" and "Saved in evals/ · 5 files" in out.out
    assert sorted(files_in(work / "evals")) == sorted(FIVE)
    local = (work / ".evals-plus-plus" / "report.html").read_bytes().decode("utf-8")
    assert "Sure ?" in local and "Sure \ud83d" not in local


def test_a_lone_surrogate_in_the_canvas_is_saved_with_a_question_mark(tmp_path):
    from canvas_fixtures import wide

    canvas = wide(1, 0)
    canvas["repo"] = "shop \udcff"

    assert save.write_report(tmp_path, canvas) == FIVE

    page = (tmp_path / "evals" / "report.html").read_bytes().decode("utf-8")
    assert "Evals++ report: shop ?</title>" in page


@pytest.mark.parametrize("kind", ["file", "link"])
def test_an_evals_that_is_not_a_folder_is_refused_in_one_line(tmp_path, monkeypatch, capsys, kind):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    (work / "evals").rename(work / "kept")
    if kind == "file":
        (work / "evals").write_text("not a folder\n")
    else:
        (work / "evals").symlink_to(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    for flag in ("--write", "--commit"):
        assert run_cli(monkeypatch, "report", flag) == 2
        out = capsys.readouterr()
        assert out.out == ""
        assert len(out.err.splitlines()) == 1 and out.err.startswith("✗ evals"), out.err
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    assert not git(work, "branch", "--list", gitreport.BRANCH).strip()


@pytest.mark.parametrize("flag", ["--write", "--commit"])
def test_json_does_not_go_with_write_or_commit(tmp_path, monkeypatch, capsys, flag):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", "--json", flag) == 2
    assert "evals++ report --json does not go with --write or --commit." in capsys.readouterr().err
    assert sorted(files_in(work / "evals")) == []


@pytest.mark.parametrize("flags", [("--json", "--write"), ("--commit", "--json")])
def test_json_with_write_or_commit_is_refused_in_one_line(tmp_path, monkeypatch, capsys, flags):
    sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", *flags) == 2
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err == (
        "✗ evals++ report --json does not go with --write or --commit. Nothing ran.\n"
    )


def test_commit_saves_then_puts_evals_on_the_branch_and_touches_nothing_else(
    tmp_path, monkeypatch, capsys
):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    head = git(work, "rev-parse", "HEAD").strip()
    branch = git(work, "symbolic-ref", "HEAD").strip()
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    index = (work / ".git" / "index").read_bytes()
    before = status(work)
    assert run_cli(monkeypatch, "report", "--commit") == 0
    out = capsys.readouterr()
    assert out.err == ""
    sha = git(work, "rev-parse", gitreport.REF).strip()
    assert git(work, "rev-parse", f"{sha}^").strip() == head
    canvas = json.loads((work / "evals" / "canvas.json").read_text())
    message = git(work, "log", "-1", "--format=%s", sha).strip()
    assert message == gitreport.report_message(canvas)
    assert message.startswith("evals++ report: ") and " passed both runs, agent" in message
    listed = git(work, "ls-tree", "--name-only", f"{sha}:evals").split()
    assert sorted(listed) == sorted(["cases", *FIVE])
    for name in FIVE:
        assert git(work, "show", f"{sha}:evals/{name}") == (work / "evals" / name).read_text()
    assert f"\nOn the branch evals-plus-plus/report · commit {sha[:7]} on HEAD {head[:7]}\n" in (
        out.out
    )
    # This repo has no remote, so the command names none.
    push = "git push --force-with-lease <remote> evals-plus-plus/report"
    assert (
        "\nNothing was pushed. This repo has no remote yet.\nOnce you add one, to push it:\n"
        f"  {push}\n\nEvals++ sent nothing.\n"
    ) in out.out
    assert "origin" not in out.out
    assert git(work, "rev-parse", "HEAD").strip() == head
    assert git(work, "symbolic-ref", "HEAD").strip() == branch
    assert (work / ".git" / "index").read_bytes() == index
    assert status(work) == before


def test_with_a_remote_the_push_command_names_it(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    git(work, "remote", "add", "origin", str(tmp_path / "remote.git"))
    assert run_cli(monkeypatch, "report", "--commit") == 0
    push = "git push --force-with-lease origin evals-plus-plus/report"
    out = capsys.readouterr().out
    assert f"\nNothing was pushed. To push it:\n  {push}\n\nEvals++ sent nothing.\n" in out
    assert "no remote" not in out


def test_a_second_commit_moves_the_branch_to_a_new_commit_on_head(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report", "--commit") == 0
    first = git(work, "rev-parse", gitreport.REF).strip()
    assert run_cli(monkeypatch, "run") == 1
    assert run_cli(monkeypatch, "report", "--commit") == 0
    second = git(work, "rev-parse", gitreport.REF).strip()
    assert second != first
    assert git(work, "rev-parse", f"{second}^").strip() == git(work, "rev-parse", "HEAD").strip()


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("no_repo", "This folder is not in a git repo"),
        ("no_identity", "git has no user name and email set."),
        ("checked_out", "is checked out"),
    ],
)
def test_a_refused_commit_says_so_in_one_line_after_saving(
    tmp_path, monkeypatch, capsys, setup, reason
):
    work = sample_repo(tmp_path, monkeypatch, capsys, commit=setup != "no_repo")
    if setup == "no_identity":
        git(work, "config", "--unset", "user.name")
        git(work, "config", "--unset", "user.email")
    if setup == "checked_out":
        git(work, "branch", gitreport.BRANCH)
        git(work, "worktree", "add", "-q", str(tmp_path / "wt"), gitreport.BRANCH)
    assert run_cli(monkeypatch, "report", "--commit") == 2
    out = capsys.readouterr()
    assert len(out.err.splitlines()) == 1 and out.err.startswith("✗ "), out.err
    assert reason in out.err
    assert sorted(files_in(work / "evals")) == sorted(FIVE)
    assert "\nNot put on the branch evals-plus-plus/report: the next line says why.\n" in out.out
    assert out.out.endswith("\n\nEvals++ sent nothing.\n")
    assert "To push it" not in out.out


def test_the_written_page_stays_under_200_kb_for_100_tools_and_30_unwired_agents(tmp_path):
    from canvas_fixtures import wide
    from evals_plus_plus.save import write_report

    for measured in (False, True):
        write_report(tmp_path, wide(100, 30, measured))
        assert (tmp_path / "evals" / "report.html").stat().st_size < 200_000


ON_DISK = (
    "It takes `evals/` as it is on disk, so case edits you have not committed and untracked "
    "files under `evals/` go on the branch too; files git ignores stay out."
)


@pytest.mark.parametrize("doc", ["README.md", "QUICKSTART.md"])
def test_the_docs_say_commit_takes_evals_as_it_is_on_disk(doc):
    # Someone who keeps other files in evals/ should know they go on a branch they may push.
    root = Path(__file__).resolve().parent.parent
    assert ON_DISK in " ".join((root / doc).read_text().split())


NO_REMOTE_DOC = (
    "It names `origin` when the repo has it, else the first remote `git remote` lists. With no "
    "remote it says `This repo has no remote yet.` and writes `<remote>` in the command: once "
    "you add a remote, put its name there."
)


@pytest.mark.parametrize("doc", ["README.md", "QUICKSTART.md"])
def test_the_docs_say_what_commit_prints_with_no_remote(doc):
    # Pasted as printed, <remote> is a shell redirect, not a name.
    root = Path(__file__).resolve().parent.parent
    assert NO_REMOTE_DOC in " ".join((root / doc).read_text().split())
    assert f"`{gitreport.NO_REMOTE}`" in NO_REMOTE_DOC


NO_REMOTE_SAID = "This repo has no remote yet."
CHANGELOG_ITEMS = (
    f"a step no case reaches says `{report.UNREACHED}` under Latest and Change, as its box does, "
    'and so does an agent found but not wired, in the steps table and in "This run against the '
    'last".',
    "A `report.html` that would pass 200 KB draws less and says how much less. It is not a hard "
    "cap:",
    "The four report files are written all or none:",
    "`--commit` takes `evals/` as it is on disk,",
    f"With no remote it says `{NO_REMOTE_SAID}` and writes `{gitreport.NO_REMOTE}` in the push "
    "command,",
    'A branch checked out in this worktree is refused with "Switch this worktree to another '
    'branch."',
    "`--json` with `--write` or `--commit` is refused in one line, exit 2.",
    "A path only in a wrapper's comment names no agent. A wrapper whose name ends in",
    "In any other wrapper a comment starts with `#` at a line's start or after a space, or with "
    "`//` or `/*` at a line's start, after any indent.",
    "A `cd` into a saved agent's folder names it when the command and the wrapper name no saved "
    "path.",
)


def test_the_changelog_lists_the_reports_later_items():
    root = Path(__file__).resolve().parent.parent
    changelog = (root / "CHANGELOG.md").read_text()
    unreleased = " ".join(changelog[: changelog.index("\n## [0.2.0]")].split())
    for item in CHANGELOG_ITEMS:
        assert item in unreleased, item
    assert NO_REMOTE_SAID in Path(save.__file__).read_text()
