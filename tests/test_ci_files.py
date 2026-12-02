"""CI's build matches a release's, and CI's recipe job runs the steps the docs page gives."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path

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


def test_the_example_installs_one_commit_until_the_first_release() -> None:
    install = steps(EXAMPLE)["Install Evals++"]["run"]
    assert re.fullmatch(
        r'python -m pip install "evals-plus-plus @ git\+https://github\.com/'
        r'AISquare-Studio/evals-plus-plus@[0-9a-f]{40}"',
        install[0],
    ), install
    assert 'After the first release: python -m pip install "evals-plus-plus==X.Y.Z"' in (
        EXAMPLE.read_text(encoding="utf-8")
    )
