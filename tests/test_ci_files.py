"""CI's build matches a release's; CI's recipe job runs the steps the docs page gives, and
those steps do what the page says."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from test_engine import run_cli, seeded_sample

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
PUBLISH = ROOT / ".github" / "workflows" / "publish-pypi.yml"
EXAMPLE = ROOT / "examples" / "github-actions" / "evals-plus-plus.yml"
PAGE = ROOT / "docs" / "github-actions.md"


def build_pins(text: str) -> dict[str, str]:
    return dict(re.findall(r"\b(build|twine|hatchling)==([\w.]+)", text))


def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def steps(path: Path) -> dict[str, dict[str, list[str]]]:
    """Each named step's top-level keys, as lines, from a workflow file laid out as ours are."""
    lines = path.read_text(encoding="utf-8").splitlines()
    found: dict[str, dict[str, list[str]]] = {}
    for i, line in enumerate(lines):
        start = re.match(r"( *)- name: (.+)$", line)
        if not start:
            continue
        keys = len(start[1]) + 2
        block = []
        for nxt in lines[i + 1 :]:
            if nxt.strip() and indent(nxt) < keys:
                break
            block.append(nxt)
        step: dict[str, list[str]] = {}
        key, body = None, None
        for nxt in block:
            m = re.match(r"( *)([\w-]+):(?: (.*))?$", nxt)
            if m and len(m[1]) == keys:
                key = m[2]
                step[key] = [] if m[3] in ("|", None) else [m[3]]
                if key == "run" and m[3] == "|":
                    body = step[key]
            elif key == "run" and body is not None:
                body.append(nxt)
        if body is not None:
            step["run"] = textwrap.dedent("\n".join(body)).strip("\n").splitlines()
        found[start[2]] = step
    return found


def holds(lines: list[str], part: list[str]) -> bool:
    return any(lines[i : i + len(part)] == part for i in range(len(lines) - len(part) + 1))


def test_ci_builds_with_the_tools_a_release_builds_with() -> None:
    publish = build_pins(PUBLISH.read_text(encoding="utf-8"))
    constraints = build_pins((ROOT / "ci" / "constraints.txt").read_text(encoding="utf-8"))
    assert sorted(publish) == ["build", "hatchling", "twine"]
    assert constraints == publish


def test_the_page_shows_the_example_file_word_for_word() -> None:
    example = EXAMPLE.read_text(encoding="utf-8")
    assert f"```yaml\n{example}```\n" in PAGE.read_text(encoding="utf-8")


def test_the_recipe_job_runs_the_steps_the_page_gives() -> None:
    example, ci = steps(EXAMPLE), steps(CI)
    names = list(example)
    tested = names[names.index("Run the saved cases") :]
    assert len(tested) >= 2, tested
    for name in tested:
        assert name in ci, name
        assert example[name]["run"], name
        assert holds(ci[name]["run"], example[name]["run"]), name
        for key in ("shell", "if"):
            assert ci[name].get(key) == example[name].get(key), (name, key)


def test_nothing_in_the_example_keeps_a_break_from_failing_the_job() -> None:
    example = steps(EXAMPLE)
    assert set(example["Run the saved cases"]) == {"run"}
    assert set(example["Say which cases did not pass"]) == {"if", "shell", "run"}
    assert not re.search(r"^\s*continue-on-error:", EXAMPLE.read_text(encoding="utf-8"), re.M)


def pinned_commit() -> str:
    install = steps(EXAMPLE)["Install Evals++"]["run"]
    m = re.fullmatch(
        r'python -m pip install "evals-plus-plus @ git\+https://github\.com/'
        r'AISquare-Studio/evals-plus-plus@([0-9a-f]{40})"',
        install[0],
    )
    assert m, install
    return m[1]


def test_the_example_installs_one_commit_until_the_first_release() -> None:
    pinned_commit()
    assert 'After the first release: python -m pip install "evals-plus-plus==X.Y.Z"' in (
        EXAMPLE.read_text(encoding="utf-8")
    )


def test_the_pinned_commit_is_on_main() -> None:
    def git(*args: str) -> int:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode

    main = "refs/remotes/origin/main"
    assert git("rev-parse", "--verify", "--quiet", main) == 0, "needs main's history"
    assert git("merge-base", "--is-ancestor", pinned_commit(), main) == 0, pinned_commit()


def show(work: Path) -> subprocess.CompletedProcess:
    """The example's Show step, run as `shell: python` runs it, in work."""
    script = work.parent / "show.py"
    script.write_text("\n".join(steps(EXAMPLE)["Say which cases did not pass"]["run"]) + "\n")
    summary = work.parent / "summary.md"
    return subprocess.run(
        [sys.executable, str(script)],
        cwd=work,
        capture_output=True,
        text=True,
        env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
    )


def test_the_show_step_prints_what_the_page_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = seeded_sample(tmp_path, monkeypatch)
    assert run_cli(monkeypatch, "run", "--json") == 1
    (work / "evals-plus-plus-result.json").write_text(capsys.readouterr().out)
    (page_output,) = re.findall(r"```text\n(.*?)```", PAGE.read_text(encoding="utf-8"), re.S)
    done = show(work)
    assert (done.returncode, done.stdout, done.stderr) == (0, page_output, "")
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert summary == f"### Evals++\n\n```text\n{page_output}```\n"


def test_the_show_step_with_no_result_says_so(tmp_path: Path) -> None:
    work = tmp_path / "sample"
    work.mkdir()
    (work / "evals-plus-plus-result.json").write_text("")
    done = show(work)
    assert done.returncode == 1
    assert done.stderr == "No result: the step above says what went wrong.\n"
