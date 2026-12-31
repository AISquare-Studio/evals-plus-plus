"""Already have evals? The finder: promptfoo, DeepEval, pytest and LangSmith tests, read and never
run, and the first screen's lines."""

from __future__ import annotations

import json
import socket
import sys
import time

import pytest

from evals_plus_plus import suites
from evals_plus_plus.engine import load_catalogue
from evals_plus_plus.look import cells
from suite_fixtures import REPOS, TRIPWIRE, build
from test_engine import run_cli, seeded_sample

TOOLS = ["refund", "create_ticket"]


@pytest.mark.parametrize(
    ("repo", "kind", "files", "cases"),
    [
        ("promptfoo", "promptfoo", ["promptfooconfig.yaml"], 1),
        ("deepeval", "deepeval", ["test_example.py"], 1),
        ("pytest", "pytest", ["tests/test_agent.py"], 3),
        ("langsmith", "langsmith", ["tests/test_my_app.py"], 1),
    ],
)
def test_each_format_is_found_from_its_documented_example(tmp_path, repo, kind, files, cases):
    found = suites.find(build(tmp_path, REPOS[repo]), TOOLS, ["python3", "agent.py"])

    assert [(s.kind, s.files, s.cases, s.exact) for s in found] == [(kind, files, cases, True)]
    first = suites.lines(found, TOOLS)
    counted = suites.count(found[0])
    assert counted == ("1 test" if cases == 1 else f"{cases} tests")
    assert (
        first[0]
        == f"Already have evals? Yes: {suites.NAMES[kind]} ({counted}), read here, not run."
    )
    assert f" {suites.NAMES[kind]} · {files[0]} · {counted}" in first
    ours = suites.ours(found[0])
    assert first[-1] == f"Kept failures go in {ours} and evals/cases/."


def test_a_repo_with_none_says_so_in_one_line_and_keeps_our_own_files(tmp_path):
    found = suites.find(build(tmp_path, REPOS["none"]), TOOLS, ["python3", "agent.py"])

    assert found == [] and suites.target(found) is None
    assert suites.lines(found, TOOLS) == [
        "Already have evals? None found here: kept failures go in evals/cases/."
    ]


def test_a_repo_with_two_names_both_and_saves_beside_the_one_with_more_cases(tmp_path):
    found = suites.find(build(tmp_path, REPOS["two"]), TOOLS, ["python3", "agent.py"])

    assert [s.kind for s in found] == ["promptfoo", "pytest"]
    assert suites.target(found).kind == "pytest"
    first = suites.lines(found, TOOLS)
    # With both counts the line passes 80 columns, so it names the two and the lines under it
    # count them.
    assert first[0] == "Already have evals? Yes: promptfoo and pytest, read here, not run."
    assert first[-1] == "Kept failures go in tests/test_evals_plus_plus.py and evals/cases/."


def test_the_finder_runs_nothing_imports_nothing_reads_no_key_and_sends_nothing(
    tmp_path, monkeypatch
):
    files = {k: v for repo in ("deepeval", "pytest", "langsmith") for k, v in REPOS[repo].items()}
    files[".env"] = "OPENAI_API_KEY=sk-not-a-real-key\n"
    files["secrets/prod.env"] = "LANGSMITH_API_KEY=ls-not-a-real-key\n"
    # Shaped like a promptfoo config, so only the name keeps the finder out of it.
    files[".env.yaml"] = "providers: [x]\ntests: []\nkey: sk-not-a-real-key\n"
    files["conftest.py"] = TRIPWIRE
    work = build(tmp_path, files)
    before = set(sys.modules)
    read = []
    real_read = suites._read
    monkeypatch.setattr(suites, "_read", lambda p: read.append(p.name) or real_read(p))

    def no_network(*args, **kwargs):
        raise AssertionError("the finder opened a socket")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.chdir(work)

    found = suites.find(work, TOOLS, ["python3", "agent.py"])

    assert {s.kind for s in found} == {"deepeval", "pytest", "langsmith"}
    assert not (work / "RAN").exists(), "a test or the agent's code ran"
    assert not {"agent", "deepeval", "langsmith", "test_example"} & (set(sys.modules) - before)
    assert read and not [n for n in read if n.startswith(".env") or n.endswith(".env")], read


def test_the_gaps_go_when_their_cases_check_a_tool_and_run_twice(tmp_path):
    files = {
        "promptfooconfig.yaml": REPOS["promptfoo"]["promptfooconfig.yaml"]
        + "      - type: tool-call-f1\n        value: [refund]\nevaluateOptions:\n  repeat: 2\n",
        "dv/test_tools.py": (
            "from deepeval.metrics import ToolCorrectnessMetric\n"
            "from deepeval.test_case import LLMTestCase, ToolCall\n\n"
            "def test_refund():\n"
            "    LLMTestCase(input='x', actual_output='y', tools_called=[],\n"
            "                expected_tools=[ToolCall(name='refund')])\n"
        ),
        "Makefile": "evals:\n\tdeepeval test run dv/test_tools.py -r 2\n",
        "agent.py": "def ask(q):\n    return {}\n",
        "tests/test_agent.py": (
            "import pytest\nfrom agent import ask\n\n"
            "@pytest.mark.repeat(3)\n"
            "def test_refund_is_called():\n"
            "    names = [c['name'] for c in ask('refund 1042')['tool_calls']]\n"
            "    assert 'refund' in names and 'create_ticket' in names\n"
        ),
        "ls/test_traj.py": (
            "import pytest\nfrom agentevals.trajectory.match import "
            "create_trajectory_match_evaluator\nfrom langsmith import testing as t\n\n"
            "@pytest.mark.langsmith\ndef test_traj():\n"
            "    ref = [{'role': 'assistant', 'tool_calls': [{'name': 'refund'}]}]\n"
            "    assert ref\n"
        ),
        "ls/run_evals.py": (
            "from langsmith import evaluate\n\n"
            "evaluate(lambda x: x, data='support-qa', num_repetitions=2)\n"
        ),
    }
    found = {s.kind: s for s in suites.find(build(tmp_path, files), TOOLS, ["python3", "agent.py"])}

    assert all(s.tool_check and s.twice for s in found.values()), found
    assert found["pytest"].reached == {"refund", "create_ticket"}
    assert {k: s.reached for k, s in found.items() if k != "pytest"} == {
        "promptfoo": {"refund"},
        "deepeval": {"refund"},
        "langsmith": {"refund"},
    }
    shown = suites.lines(list(found.values()), TOOLS)
    # Four kinds: the question has room for two, so each is said under the blank line.
    text = "\n".join(shown[shown.index("") + 1 :])
    assert text.count("checks a tool call · runs twice") == 4
    assert text.count("no case reaches create_ticket") == 3
    for kind in suites.KINDS:
        assert suites.NO_TOOL_CHECK[kind] not in text and suites.RUNS_ONCE[kind] not in text


def test_without_them_each_format_names_both_gaps_in_its_own_words(tmp_path):
    for repo in ("promptfoo", "deepeval", "pytest", "langsmith"):
        folder = tmp_path / repo
        found = suites.find(build(folder, REPOS[repo]), TOOLS, ["python3", "agent.py"])
        text = " · ".join(line.strip() for line in suites.lines(found, TOOLS))
        assert suites.NO_TOOL_CHECK[repo] in text and suites.RUNS_ONCE[repo] in text, text
        assert "no case reaches refund, create_ticket" in text


def test_no_tools_list_known_names_no_unreached_tool(tmp_path):
    found = suites.find(build(tmp_path, REPOS["pytest"]), [], ["python3", "agent.py"])
    assert not any("no case reaches" in line for line in suites.lines(found, []))


def test_promptfoo_files_named_by_tests_are_followed_and_counted(tmp_path):
    files = {
        "evals/promptfooconfig.yaml": (
            "providers: [openai:gpt-4.1-mini]\n"
            "tests:\n"
            "  - file://cases/*.yaml\n"
            "  - file://more.csv\n"
            "  - file://rows.jsonl\n"
            "  - file://../../outside.yaml\n"
        ),
        "evals/cases/a.yaml": "- vars: {question: one}\n- vars: {question: two}\n",
        "evals/cases/b.yaml": "tests:\n  - vars:\n      question: three\n",
        "evals/more.csv": "question,__expected\nfour,contains: 4\nfive,contains: 5\n",
        "evals/rows.jsonl": '{"vars": {"question": "six"}}\n\n{"vars": {"question": "seven"}}\n',
    }
    (tmp_path / "outside.yaml").write_text("- vars: {question: never}\n")
    (s,) = suites.find(build(tmp_path / "repo", files), TOOLS, [])

    assert s.kind == "promptfoo" and s.cases == 7 and s.var == "question"
    assert s.files == [
        "evals/cases/a.yaml",
        "evals/cases/b.yaml",
        "evals/more.csv",
        "evals/promptfooconfig.yaml",
        "evals/rows.jsonl",
    ]
    # The fourth names a file outside the repo, which is never read, so the count is a floor.
    assert not s.exact and suites.count(s) == "at least 7 tests"
    assert suites.ours(s) == "evals/evals-plus-plus.tests.yaml"


def outside_refs(tmp_path) -> dict:
    """A promptfoo config with one test of its own and two absolute refs to a folder outside the
    repo, one of them a glob."""
    shared = tmp_path / "shared-evals"
    shared.mkdir()
    (shared / "a.yaml").write_text("- vars: {question: never}\n")
    return {
        "promptfooconfig.yaml": (
            "providers: [openai:gpt-4.1-mini]\n"
            "tests:\n"
            "  - vars: {question: one}\n"
            f"  - file://{shared.as_posix()}/*.yaml\n"
            f"  - file://{shared.as_posix()}/a.yaml\n"
        )
    }


def test_an_absolute_file_ref_or_glob_is_left_unread_and_makes_the_count_a_floor(tmp_path):
    (s,) = suites.find(build(tmp_path / "repo", outside_refs(tmp_path)), TOOLS, [])

    assert s.kind == "promptfoo" and s.cases == 1 and s.files == ["promptfooconfig.yaml"]
    assert not s.exact and suites.count(s) == "at least 1 test"


def test_an_absolute_file_glob_never_stops_the_agent_step(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    build(work, outside_refs(tmp_path))

    assert run_cli(monkeypatch, "agent") == 0

    out = capsys.readouterr().out.splitlines()
    assert out[2] == "Already have evals? Yes: promptfoo (at least 1 test), read here, not run."


def test_a_promptfoo_config_with_its_own_name_is_found_by_its_keys(tmp_path):
    files = {
        "evals/support.yaml": "prompts: [p]\nproviders: [x]\ntests:\n  - vars: {q: a}\n",
        "deploy/app.yaml": "name: app\ntests: none\n",
        ".github/workflows/ci.yaml": "jobs:\n  eval:\n    steps:\n      - run: npx promptfoo@latest"
        " eval -c evals/support.yaml --repeat 3\n",
    }
    (s,) = suites.find(build(tmp_path, files), TOOLS, [])
    assert (s.kind, s.files, s.cases, s.twice) == ("promptfoo", ["evals/support.yaml"], 1, True)


def test_a_generator_or_a_non_literal_parametrize_makes_the_count_a_floor(tmp_path):
    files = {
        "promptfooconfig.yaml": "providers: [x]\ntests: file://make_tests.py:create_tests\n",
        "make_tests.py": TRIPWIRE,
        "tests/test_cases.py": (
            "import openai\nimport pytest\n\nCASES = [1, 2]\n\n"
            "@pytest.mark.parametrize('case', CASES)\ndef test_case(case):\n    assert case\n"
        ),
    }
    found = suites.find(build(tmp_path, files), TOOLS, [])
    assert [(s.kind, s.cases, s.exact) for s in found] == [
        ("promptfoo", 0, False),
        ("pytest", 1, False),
    ]
    assert [suites.count(s) for s in found] == ["cases not counted", "at least 1 test"]
    assert not (tmp_path / "RAN").exists()


def test_pytest_reads_its_own_file_names_from_its_config(tmp_path):
    files = {
        "pytest.ini": "[pytest]\npython_files = check_*.py\n",
        "checks/check_agent.py": "import anthropic\n\ndef test_a():\n    assert 1\n",
        "checks/test_ignored.py": "import anthropic\n\ndef test_b():\n    assert 1\n",
    }
    (s,) = suites.find(build(tmp_path, files), TOOLS, [])
    assert (s.kind, s.files) == ("pytest", ["checks/check_agent.py"])


def test_datasets_kept_in_a_service_are_named_not_read_and_an_export_is_counted(tmp_path):
    files = {
        "evals/run.py": (
            "from langsmith import Client, evaluate\n\nclient = Client()\n"
            "client.create_dataset(dataset_name='refunds v2')\n"
            "evaluate(lambda x: x, data='support-qa')\n"
        ),
        "test_golden.py": (
            "from deepeval.dataset import EvaluationDataset\n\n"
            "dataset = EvaluationDataset()\ndataset.pull(alias='My Dataset')\n"
        ),
    }
    work = build(tmp_path, files)
    found = {s.kind: s for s in suites.find(work, TOOLS, [])}

    assert found["langsmith"].remote == ["refunds v2", "support-qa"]
    assert found["deepeval"].remote == ["My Dataset"]
    lines = suites.lines(list(found.values()), TOOLS)
    assert "   2 datasets kept in LangSmith, not read: refunds v2, support-qa" in lines
    assert "   1 dataset kept in Confident AI, not read: My Dataset" in lines
    assert "   it needs a key. Export one here as refunds v2.jsonl to count it." in lines
    assert lines[-1] == "No file of theirs to write beside: kept failures go in evals/cases/."

    (work / "evals" / "support-qa.jsonl").write_text('{"inputs": {}}\n{"inputs": {}}\n')
    s = next(s for s in suites.find(work, TOOLS, []) if s.kind == "langsmith")
    assert (s.cases, s.exports, s.exported) == (2, ["evals/support-qa.jsonl"], ["support-qa"])
    shown = suites.lines([s], TOOLS)
    assert "   1 dataset kept in LangSmith, not read: refunds v2" in shown
    assert " LangSmith · evals/support-qa.jsonl · 2 tests" in shown


def test_langsmith_vitest_files_are_found_by_their_import(tmp_path):
    files = {
        "src/agent.eval.ts": (
            'import * as ls from "langsmith/vitest";\n'
            'ls.describe("agent", () => {\n  ls.test("one", {inputs: {}}, async () => {});\n'
            '  ls.test("two", {inputs: {}}, async () => {});\n});\n'
        ),
        "src/other.test.ts": 'import { test } from "vitest";\ntest("x", () => {});\n',
    }
    (s,) = suites.find(build(tmp_path, files), TOOLS, [])
    assert (s.kind, s.files, s.cases, s.writable) == ("langsmith", ["src/agent.eval.ts"], 2, False)


def test_folders_that_hold_no_project_code_are_skipped(tmp_path):
    files = {
        f"{d}/test_x.py": "import openai\n\ndef test_x():\n    assert 1\n"
        for d in ("node_modules/pkg", ".venv/lib", "venv", ".evals-plus-plus/runs", "build")
    }
    assert suites.find(build(tmp_path, files), TOOLS, []) == []


@pytest.mark.parametrize("repo", sorted(REPOS))
def test_the_go_questions_lines_are_at_most_three_and_fit_its_box(tmp_path, repo):
    found = suites.find(build(tmp_path, REPOS[repo]), TOOLS, ["python3", "agent.py"])
    said = suites.question(found, TOOLS)

    assert 1 <= len(said) <= 3 and said[0].startswith("Already have evals? ")
    # 78, not 80: the question box draws two cells before each line.
    assert all(cells(line) <= 78 for line in said), said
    shown = suites.lines(found, TOOLS)
    assert shown[: len(said)] == said
    if len(found) == 1:
        # One kind: both gaps in its own words, and each tool no case reaches, by name.
        (s,) = found
        text = " · ".join(line.strip() for line in said)
        assert suites.NO_TOOL_CHECK[s.kind] in text and suites.RUNS_ONCE[s.kind] in text
        assert "no case reaches refund, create_ticket" in text
    if len(found) == 2:
        assert [line.split(":")[0] for line in said[1:]] == [f" {s.name}" for s in found]


def test_the_go_questions_lines_fit_its_box_with_long_names_and_a_service_dataset(tmp_path):
    deep = "/".join(["a-rather-long-folder-name"] * 5)
    tools = [f"tool_{i}_with_a_long_name" for i in range(12)] + ["検索ツール"]
    files = {
        f"{deep}/tests/test_日本語のテスト.py": "import openai\n\ndef test_a():\n    assert 1\n",
        "run.py": "from langsmith import evaluate\n\nevaluate(f, data='refunds v2')\n",
    }
    found = suites.find(build(tmp_path, files), tools, [])
    for kinds in (found, found[:1], found[1:]):
        said = suites.question(kinds, tools)
        assert len(said) <= 3 and all(cells(line) <= 78 for line in said), said
    (ls,) = [s for s in found if s.kind == "langsmith"]
    assert suites.question([ls], tools)[1] == " 1 dataset in LangSmith, not read without a key"


def test_a_go_question_with_25_drafts_stays_under_the_cut(tmp_path):
    """Built as the skill says, at its longest: 25 drafts over every failure mode on for one kind
    of agent, longest names first, three lines of evals at full width and the long round's line."""
    from test_plugin import SKILLS, section, split_skill

    body = split_skill(SKILLS[0])[1]
    brk = section(body, "Break")
    assert "cut each input longer than 40 characters to its first 40 and `…`" in brk
    assert (
        "If it would still pass 1,900, as a round over many failure modes can, cut them to 30."
        in brk
    )
    line = (
        "This round may pass <L> minutes. Then Claude Code moves it to the background, "
        "where it goes on: type nothing until it ends."
    )
    assert line in body
    agent = "a-support-agent-with-a-long-name-for-tests"
    on = [e for e in load_catalogue() if "off_by_default" not in e]

    def go(names: list[str], width: int) -> str:
        # The skill gives each entry 1 to 3 inputs, never more than 25 in all.
        total = min(25, 3 * len(names))
        counts = [1] * len(names)
        for i in range(total - len(names)):
            counts[i % len(names)] += 1
        text, n = f"Run {total} inputs, each twice: {2 * total} calls to {agent}?\n", 0
        for i, name in enumerate(names):
            text += f"\n{name.upper()}\n"
            for _ in range(counts[i]):
                n += 1
                said = "x" * 200
                said = said if len(said) <= width else said[:width] + "…"
                text += f" {n}. {said}\n"
        text += "\nSkipped: none.\n\n" + "\n".join(["y" * 78] * 3)
        return text + "\n\n" + line.replace("<L>", "1000")

    longest = 0
    for kind in ("support", "rag", "coding", "sales"):
        names = sorted((e["name"] for e in on if kind in e["kinds"]), key=len, reverse=True)
        at_40 = go(names, 40)
        asked = at_40 if len(at_40) < 1900 else go(names, 30)
        assert n_drafts(asked) == 25
        assert len(asked) < 1900, (kind, len(asked))
        longest = max(longest, len(at_40))
    # The second cut is needed: at 40 the widest kind's round would pass the cut.
    assert longest >= 1900
    # Uncut, 65-character inputs would pass it: the cut is what keeps the evals lines on screen.
    starters = [e["name"] for e in on if e["found_by"] == "Evals++ starter set"]
    assert len(go(starters, 65)) > 1900


def n_drafts(question: str) -> int:
    return sum(1 for line in question.splitlines() if line[:4].strip().rstrip(".").isdigit())


def test_every_line_fits_80_columns_with_long_paths_many_tools_and_wide_names(tmp_path):
    deep = "/".join(["a-rather-long-folder-name"] * 5)
    tools = [f"tool_{i}_with_a_long_name" for i in range(12)] + ["検索ツール"]
    files = {
        f"{deep}/tests/test_日本語のテスト.py": "import openai\n\ndef test_a():\n    assert 1\n",
        f"{deep}/promptfooconfig.yaml": REPOS["promptfoo"]["promptfooconfig.yaml"],
        "run.py": "from langsmith import evaluate\n\n"
        + "".join(f"evaluate(f, data='dataset-{i}-{'x' * 30}')\n" for i in range(6)),
    }
    found = suites.find(build(tmp_path, files), tools, [])
    lines = suites.lines(found, tools)
    assert len(found) == 3
    # 80 as a number, not the module's own constant, so widening it cannot pass this test.
    assert all(cells(line) <= 80 for line in lines), [
        (cells(line), line) for line in lines if cells(line) > 80
    ]
    assert any(" more" in line for line in lines)


def test_the_agent_step_prints_the_lines_under_its_two(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    build(work, REPOS["pytest"])
    cfg = json.loads((work / "evals-plus-plus.json").read_text())["agent"]

    assert run_cli(monkeypatch, "agent") == 0

    out = capsys.readouterr().out.splitlines()
    found = suites.find(work, list(cfg["tools"]), cfg["command"])
    assert out[2:] == suites.lines(found, cfg["tools"])
    # The lines above the blank line are the ones that end the Go? question.
    assert out[2:6] == [
        "Already have evals? Yes: pytest (3 tests), read here, not run.",
        " no assert reads the tool calls · pytest runs each test once",
        " no case reaches create_ticket, refund",
        "",
    ]
    assert out[2:5] == suites.question(found, cfg["tools"])
    assert out[-1] == "Kept failures go in tests/test_evals_plus_plus.py and evals/cases/."
    assert not (work / "RAN").exists()


def test_the_skills_go_question_example_is_what_the_engine_prints():
    from test_plugin import SKILLS, section, split_skill

    files = {
        "agent.py": "def reply(q):\n    return q\n",
        "tests/test_agent.py": "import pytest\nfrom agent import reply\n\n"
        "@pytest.mark.parametrize('q', ['a', 'b', 'c', 'd', 'e'])\n"
        "def test_reply(q):\n    assert reply(q)\n",
    }
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        found = suites.find(build(Path(folder), files), ["refund"], ["python3", "agent.py"])
    printed = suites.lines(found, ["refund"])
    brk = section(split_skill(SKILLS[0])[1], "Break")
    question = brk[brk.index("     Run 21 inputs, each twice: 42 calls to support-bot?") :]
    question = question[: question.index("```")].rstrip().splitlines()
    # The question ends with every line above the agent step's blank line: the gaps with it.
    above = printed[: printed.index("")]
    assert [line[5:] for line in question[-3:]] == above == suites.question(found, ["refund"])
    assert "no assert reads the tool calls" in above[1] and "no case reaches refund" in above[2]
    assert "   ```text\n   Already have evals?" not in brk


def test_a_repeat_in_a_promptfoo_test_or_a_langsmith_marker_counts_as_running_twice(tmp_path):
    files = {
        "promptfooconfig.yaml": "providers: [x]\ntests:\n  - vars: {q: a}\n    options:\n"
        "      repeat: 2\n",
        "tests/test_ls.py": "import pytest\n\n"
        "@pytest.mark.langsmith(repetitions=3)\ndef test_a():\n    assert 1\n",
    }
    found = suites.find(build(tmp_path, files), TOOLS, [])
    assert [(s.kind, s.twice) for s in found] == [("promptfoo", True), ("langsmith", True)]


@pytest.mark.parametrize(
    ("repo", "files", "cases", "said"),
    [
        ("promptfoo-json", ["promptfooconfig.json"], 1, "1 test"),
        ("promptfoo-js", ["promptfooconfig.js"], 0, "cases not counted"),
    ],
)
def test_a_promptfoo_config_in_json_or_js_is_found_and_counted_where_it_can_be(
    tmp_path, repo, files, cases, said
):
    (s,) = suites.find(build(tmp_path, REPOS[repo]), TOOLS, ["python3", "agent.py"])

    assert (s.kind, s.files, s.cases, s.config, s.var) == (
        "promptfoo",
        files,
        cases,
        files[0],
        "question",
    )
    assert suites.count(s) == said and s.writable
    assert f" promptfoo · {files[0]} · {said}" in suites.lines([s], TOOLS)
    assert suites.lines([s], TOOLS)[-1] == (
        "Kept failures go in evals-plus-plus.tests.yaml and evals/cases/."
    )


def test_a_js_config_that_checks_a_tool_and_repeats_has_neither_gap(tmp_path):
    files = {
        "promptfooconfig.js": "module.exports = {\n  evaluateOptions: { repeat: 2 },\n"
        "  tests: [{ assert: [{ type: 'tool-call-f1', value: ['refund'] }] }],\n};\n"
    }
    (s,) = suites.find(build(tmp_path, files), TOOLS, [])
    assert (s.tool_check, s.twice, s.reached) == (True, True, {"refund"})


def test_a_deepeval_script_that_only_calls_evaluate_is_found(tmp_path):
    work = build(tmp_path, REPOS["deepeval-script"])
    (s,) = suites.find(work, TOOLS, ["python3", "agent.py"])

    assert (s.kind, s.files, s.cases, s.exact) == ("deepeval", ["eval_agent.py"], 1, True)
    assert suites.ours(s) == "test_evals_plus_plus_deepeval.py"
    assert not (work / "RAN").exists()
    built = (
        "from deepeval import evaluate\nfrom deepeval.test_case import LLMTestCase\n\n"
        "cases = [LLMTestCase(input=q, actual_output='') for q in 'ab']\n"
        "cases.append(LLMTestCase(input='c', actual_output=''))\n"
        "evaluate(cases, [])\n"
    )
    (t,) = suites.find(build(tmp_path / "built", {"run_evals.py": built}), TOOLS, [])
    assert (t.cases, t.exact, suites.count(t)) == (2, False, "at least 2 tests")


# ----- evals tools found and not read ------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "text", "found"),
    [
        ("a.py", "import phoenix as px\n", "Phoenix/Arize"),
        ("a.py", "from phoenix.evals import llm_classify\n", "Phoenix/Arize"),
        ("a.py", "from arize.otel import register\n", "Phoenix/Arize"),
        ("a.ts", 'import { register } from "@arizeai/phoenix-otel";\n', "Phoenix/Arize"),
        ("a.py", "    from ragas import evaluate\n", "ragas"),
        ("a.py", "from inspect_ai import Task, task\n", "inspect_ai"),
        ("a.py", "from braintrust import Eval\n", "braintrust"),
        ("a.js", "const { Eval } = require('braintrust');\n", "braintrust"),
        ("a.py", "from phoenix.models import Bird\n", None),
        ("a.py", "import ragas_like\n# import ragas\n", None),
        ("a.js", 'say("braintrust");\n', None),
    ],
)
def test_four_more_tools_are_found_by_their_imports(tmp_path, name, text, found):
    (tmp_path / name).write_text(text)
    assert suites.look(tmp_path) == ([], [found] if found else [])


def test_blank_lines_do_not_slow_the_finder(tmp_path):
    names = "# deepeval langsmith ragas inspect_ai braintrust arize phoenix openai\n"
    (tmp_path / "test_a.py").write_text(names + "\n" * 60000 + "x = 1\n")
    (tmp_path / "pyproject.toml").write_text("\n" * 120000 + "x = 1\n")
    began = time.process_time()
    assert suites.look(tmp_path) == ([], [])
    # Where a pattern finds nothing, each blank line once read all the ones after it: seconds for
    # each of the seven patterns, and now a few ms.
    assert time.process_time() - began < 2


def test_the_first_screen_says_they_are_found_not_read(tmp_path):
    others = list(suites.OTHERS)
    said = " Also found, not read: Phoenix/Arize, ragas, inspect_ai and braintrust."
    alone = suites.lines([], TOOLS, others)
    assert alone[:2] == suites.question([], TOOLS, others) == [suites.ONLY_OTHERS, said]
    assert alone[2] == "" and alone[-1].endswith("kept failures go in evals/cases/.")
    assert all(cells(line) <= suites.QWIDTH for line in alone)
    found = suites.find(build(tmp_path, REPOS["pytest"]), TOOLS, ["python3", "agent.py"])
    # Beside a suite it does read, one line under the question's own, and no other word changes.
    with_, without = suites.lines(found, TOOLS, others), suites.lines(found, TOOLS)
    assert [line for line in with_ if line not in without] == [said]
    assert with_[-1] == without[-1]


def test_the_agent_step_names_them(tmp_path, monkeypatch, capsys):
    (seeded_sample(tmp_path, monkeypatch) / "score.py").write_text("import ragas\n")
    assert run_cli(monkeypatch, "agent") == 0
    assert " Also found, not read: ragas." in capsys.readouterr().out.splitlines()
