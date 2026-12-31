"""A run counts only for the agent it ran: the name a result file gives it, what that name leaves
out, and each reader."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from evals_plus_plus import coverage, engine, fix, scorecard, theirs, whose
from evals_plus_plus.canvas import build_canvas
from evals_plus_plus.look import Look, cells
from test_base_gate import FAIL, GOOD, PASS, set_answers
from test_canvas import SHOP_TOOLS, WHEN, make_folder, write_run
from test_changed import _own_git, agent, commit, go, put, ran, runs_of  # noqa: F401
from test_engine import run_cli, write_drafts
from test_hide import LONG, SHORT, with_
from test_scorecard import card_of

ROOT = Path(__file__).resolve().parent.parent
RUN_1, RUN_2 = "20261230T090000Z-000001", "20261230T100000Z-000002"
P, F = True, False
OURS, OTHER = ["python3", "agent.py"], ["python3", "other.py"]


# ----- the name -----------------------------------------------------------------------------------


def test_the_name_survives_a_harmless_edit_and_changes_with_the_command(tmp_path):
    path = tmp_path / "evals-plus-plus.json"

    def named(text: str) -> str:
        path.write_text(text)
        return whose.agent_id(engine.load_agent(path, program=False)["command"])

    first = named('{"agent": {"command": ["python3", "agent.py"], "tools": {}}}')
    same = [
        '{"agent":{"tools":{},"command":["python3","agent.py"]}}',
        '{\n  "watch": ["a.py"],\n  "agent": {"timeout_s": 9, "tools": {},\n'
        '    "command": [\n "python3",\n "\\u0061gent.py"]}\n}\n',
    ]
    assert [named(text) for text in same] == [first, first]
    assert len(first) == 64 and int(first, 16)
    others = [
        ["python3", "other.py"],
        ["python", "agent.py"],
        ["agent.py", "python3"],
        ["python3 agent.py"],
        ["python3", "agent.py", "--fast"],
        ["python3", "agent.py", ""],
        ["python3", "Agent.py"],
    ]
    names = {whose.agent_id(command) for command in others}
    assert len(names) == len(others) and first not in names


SECRETS = (SHORT, "/" + LONG[:9] + "+/" + LONG[9:], "correct horse battery")
# Each holds {s}, a value that looks like a secret.
HOLDS = [
    ["python3", "agent.py", "--api-key", "{s}"],
    ["python3", "agent.py", "--api-key={s}"],
    ["python3", "agent.py", "--api-key:{s}"],
    ["python3", "agent.py", "-token", "{s}"],
    ["python3", "agent.py", "--openaiApiKey", "{s}"],
    ["python3", "agent.py", "--db_password", "{s}", "--fast"],
    ["python3", "agent.py", "--tokens", "{s}"],
    ["env", "OPENAI_API_KEY={s}", "python3", "agent.py"],
    ["docker", "run", "-e", "PGPASSWORD={s}", "img"],
    ["docker", "run", "--env=GH_PAT={s}", "img"],
    ["docker", "run", "-eAPI_KEY={s}", "img"],
    ["curl", "-H", "Authorization: Bearer {s}", "https://host/x"],
    ["curl", "-HX-Api-Key: {s}", "https://host/x"],
    ["curl", "-H", "Cookie: a=b; session={s}", "https://host/x"],
    ["curl", "-H", "Accept: x/y\nX-Auth-Token: {s}", "https://host/x"],
    ["curl", "-u", "admin:{s}", "https://host/x"],
    ["curl", "-uadmin:{s}", "https://host/x"],
    ["curl", "--user=admin:{s}", "https://host/x"],
    ["agent", "--config", '{"model": "a", "api_key": "{s}", "top": 1}'],
    ["agent", "--config", '{\\"api_key\\": \\"{s}\\"}'],
    ["agent", "--say", "Be kind. The password: {s}"],
    ["agent", "--say", "the api key = {s}"],
    ["agent", "--auth", "Bearer", "{s}"],
    ["agent", "--dbpass", "{s}"],
    ["agent", "-auth", "-api-key", "{s}"],
    ["agent", "--oauth", "{s}"],
    ["env", "SMTPPASS={s}", "agent"],
    ["env", "DBPWD={s}", "agent"],
    ["agent", "--config", '{"api_key": "ab\\"{s}", "top": 1}'],
    ["agent", "--config", 'api_key = "ab\\"{s}"'],
    ["agent", "--config", '{\\"api_key\\": \\"ab\\\\\\"{s}\\"}'],
    ["make", "run", "ARGS=--api-key {s}"],
    ["ssh", "h", "agent --api-key {s} --fast"],
]
# A shell reads these, so a value with a space or a quote is written as a shell takes it.
SHELL = [
    """python3 agent.py --config '{"api_key": "ab\\\\"{s}"}'""",
    "OPENAI_API_KEY='{s}' python3 agent.py",
    'export TOKEN="{s}"; python3 agent.py',
    "A=1;TOKEN='{s}';python3 agent.py",
    "cd app && python3 agent.py --api-key '{s}' --fast",
    "curl -H 'Authorization: Bearer {s}' https://host/x | python3 agent.py",
    "bash -c \"TOKEN='{s}' python3 agent.py\"",
    "TOKEN='{s}' python3 'agent.py",
]


KEYS = [
    "sk-" + "proj-abcdEFGH1234",
    "gh" + "p_abcdEFGH1234abcd",
    "xox" + "b-1234-abcdEFGH",
    "AK" + "IAABCDEFGH12345678",
    "ey" + "JhbGciOiJIUzI1.eyJzdWIiOiIx.c2ln",
    LONG,
    "9f86d081" + "884c7d659a2feaa0",
    "asst_" + "a1B2c3D4e5F6g7H8i9J0",
    "3f2504e0-4f89-11d3-9a0c-" + "0305e82c3301",
]


PAIRS = [
    ("python3 support_agent_v1_final.py", "python3 support_agent_v2_final.py"),
    ("python3 agent.py --model gpt-4.1-2025-04-14", "python3 agent.py --model gpt-4.1-2025-05-01"),
    ("agent --model claude-sonnet-4-5-20250929", "agent --model claude-opus-4-5-20251101"),
    (
        "agent --model accounts/fireworks/models/llama-v3p1-405b-instruct",
        "agent --model accounts/fireworks/models/llama-v3p1-70b-instruct",
    ),
    ("agent --model meta-llama/Llama-3.2-3B-Instruct", "agent --model Qwen/Qwen2.5-32B-Instruct"),
    ("agent --max-tokens 200", "agent --max-tokens 400"),
    ("agent --max_tokens=200", "agent --max_tokens=400"),
    ("agent --tokenizer a", "agent --tokenizer b"),
    ("agent --author a", "agent --author b"),
    ("agent --no-auth a.py", "agent --no-auth b.py"),
    ("agent --profile MyCustomerSupportAgentV2", "agent --profile MyCustomerSupportAgentV3"),
    ("docker run -u 1000:1000 a", "docker run -u 1001:1000 a"),
    ("docker run -p 8080:80 a", "docker run -p 8081:80 a"),
    ("agent --url https://host:8080/a", "agent --url https://host:8080/b"),
    (
        "agent --config config/production/settings.json",
        "agent --config config/staging/settings.json",
    ),
    ("agent --api-key x --model a", "agent --api-key x --model b"),
]


# Two commands of each pair differ in a value that is no secret, so they are two agents.
@pytest.mark.parametrize(("one", "two"), PAIRS)
def test_an_ordinary_value_tells_two_agents_apart(one, two):
    for wrap in (str.split, lambda line: ["sh", "-c", line]):
        assert whose.agent_id(wrap(one)) != whose.agent_id(wrap(two))


@pytest.mark.parametrize("command", [*HOLDS, *(["sh", "-c", line] for line in SHELL)])
def test_the_name_is_the_same_whatever_the_secret_is(command):
    # So no one who has a result file can tell a right guess of it from a wrong one.
    names = {whose.agent_id(with_(command, secret)) for secret in SECRETS}
    assert len(names) == 1
    # What stands beside the value still names the agent.
    assert whose.agent_id(["other", *with_(command, SHORT)[1:]]) not in names


@pytest.mark.parametrize(
    "command",
    [
        ["agent", "--db", "postgres://app:{s}@host/db"],
        ["agent", "--db", "https://{s}@host/x"],
        ["agent", "--url", "https://host/x?api_key={s}&n=1"],
        ["agent", "--urls", "https://a/x,https://app:{s}@host/y"],
        ["agent", "--urls", "https://app:{s}@host/x,https://b:{s}@host/y"],
        ["agent", "--urls", "https://host:80/x,https://app:{s}@host/y,https://b/z"],
        ["agent", "--cookie", "a={s}"],
        ["agent", "bearer {s}"],
    ],
)
def test_the_name_is_the_same_whatever_a_sign_in_is(command):
    names = {whose.agent_id(with_(command, s)) for s in (SHORT, LONG, "a@b" + SHORT)}
    assert len(names) == 1


def test_the_name_is_the_same_whatever_a_private_key_is():
    pem = "-----BEGIN " + "PRIVATE KEY-----\n%s\n-----END PRIVATE KEY-----"
    assert len({whose.agent_id(["agent", "with " + pem % key]) for key in ("MIIa", "MIIb")}) == 1


def test_the_value_of_each_name_security_lists_is_left_out():
    text = (Path(__file__).parent.parent / "SECURITY.md").read_text(encoding="utf-8")
    text = text[text.index("has one of these words") : text.index("It takes out")]
    listed = re.findall(r"`([a-z]+)`", text)
    assert len(listed) == 29
    for name in (*listed, "dbpass", "PGPASS", "DBPWD", "sshpass", "smtpAuth", "oauthstate"):
        for said in (name, name.upper(), "my_" + name, "app-" + name):
            for form in (["--" + said, "%s"], ["--" + said + "=%s"], [said + "=%s"]):
                made = {whose.agent_id([w.replace("%s", s) for w in form]) for s in (SHORT, "a")}
                assert len(made) == 1, form


def test_a_number_after_the_name_of_a_limit_names_the_agent():
    for name in ("--max-tokens", "--maxTokens", "--token-limit", "--num_tokens"):
        assert len({whose.agent_id(["x", name, n]) for n in ("200", "400")}) == 2
        assert len({whose.agent_id(["x", name, s]) for s in (SHORT, "other")}) == 1
    for name in ("--tokens", "--token", "--pin", "--api-key"):
        assert len({whose.agent_id(["x", name, n]) for n in ("200", "400")}) == 1


@pytest.mark.parametrize("key", KEYS)
def test_the_name_is_the_same_whatever_the_key_is(key):
    other = key[:-3] + "".join("x7Q"[i] for i in range(3))
    assert whose.agent_id(["agent", key]) == whose.agent_id(["agent", other])


def test_the_prompt_in_a_command_tells_two_agents_apart():
    says = ["Be kind. Reply with the keys: name, id.", "Be kind. Reply with the keys: name, age."]
    assert len({whose.agent_id(["claude", "-p", said]) for said in says}) == 2


# ----- each reader --------------------------------------------------------------------------------


def run_by(folder: Path, command: list[str] | None, run_id: str, results: dict, **more) -> Path:
    """A result file of a run of this command, or, with None, as 0.3.0 wrote it."""
    write_run(folder, run_id, "1", results)
    path = folder / ".evals-plus-plus" / "runs" / f"{run_id}.json"
    data = json.loads(path.read_text())
    if command is not None:
        data["agent_sha256"] = whose.agent_id(command)
    path.write_text(json.dumps({**data, **more}))
    return path


@pytest.fixture
def shop(tmp_path) -> Path:
    """One full run of this agent, in which case a passed, then a later one of another agent, in
    which it broke at refund."""
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {}})
    run_by(folder, OURS, RUN_1, {"a": (P, P, [])})
    run_by(folder, OTHER, RUN_2, {"a": (F, F, ["refund"])})
    return folder


NOTE = (
    "Left out 1 run of another command than the one in evals-plus-plus.json: kept, not counted here"
)
RUN_IT = "kept, not counted here. To test this one: evals++ run"


def test_the_canvas_leaves_out_another_agents_run_and_counts_it(shop):
    canvas = build_canvas(shop, WHEN, None)
    assert (canvas["pass_rate"]["run_id"], canvas["pass_rate"]["passed_both"]) == (RUN_1, 1)
    assert (canvas["runs_read"], canvas["runs_of_another_agent"]) == (1, 1)
    refund = next(s for s in canvas["agents"][0]["steps"] if s["name"] == "refund")
    assert (refund["cases"], refund["calls"]) == (0, None)


def test_coverage_leaves_out_another_agents_run_and_says_so(shop, monkeypatch, capsys):
    monkeypatch.chdir(shop)
    assert run_cli(monkeypatch, "coverage", "--json") == 0
    said = json.loads(capsys.readouterr().out)
    assert (said["coverage"]["covered"], said["runs_of_another_agent"]) == (1, 1)
    assert run_cli(monkeypatch, "coverage") == 0
    out = capsys.readouterr().out
    assert "1 of 4 steps covered (25%)" in out and NOTE in " ".join(out.split())
    assert RUN_IT not in " ".join(out.split())


def test_an_agent_that_never_ran_has_no_coverage(tmp_path, monkeypatch, capsys):
    folder = make_folder(tmp_path, {}, {"a": {}})
    for n in (1, 2):
        run_by(folder, OTHER, f"20261230T0{n}0000Z-000001", {"a": (P, P, [])})
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "coverage") == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Not tested yet" in out and "100%" not in out
    # Said before what is missing, so it does not read as results that are gone.
    assert out.index("Left out 2 runs") < out.index("Not tested yet")
    assert "Left out 2 runs of another command" in out and RUN_IT in out
    assert run_cli(monkeypatch, "report") == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "not run yet: 1 saved case" in out and "Left out 2 runs of another command" in out
    assert RUN_IT in out and out.index("Left out 2 runs") < out.index("not run yet: 1")


def test_the_scorecard_leaves_out_another_agents_run_and_says_so(shop):
    card = card_of(shop)
    assert (card["run"]["run_id"], card["others"]) == (RUN_1, 1)
    assert NOTE in " ".join(scorecard.draw(Look(), card).split())
    # Nor is one the run before, for what regressed.
    run_by(shop, OURS, "20261230T110000Z-000003", {"a": (F, F, [])})
    assert card_of(shop)["run"]["regressed"]["run_id"] == RUN_1


@pytest.mark.parametrize("width", [40, 80, 120])
def test_the_note_fits_the_screen(shop, width):
    look = Look(fit=True, width=width)
    canvas = build_canvas(shop, WHEN, None)
    for text in (scorecard.draw(look, card_of(shop)), coverage.draw(look, canvas, None)):
        assert "Left out" in text
        assert all(cells(line) <= width for line in text.splitlines())


def test_a_partial_run_of_another_agent_is_not_named_as_a_newer_one(shop):
    run_by(shop, OTHER, "20261230T110000Z-000003", {"a": (P, P, [])}, partial=True)
    assert scorecard.newer_partial(shop, whose.agent_id(OURS)) is None
    assert scorecard.newer_partial(shop, whose.agent_id(OTHER)).endswith("000003.json")
    assert card_of(shop)["others"] == build_canvas(shop, WHEN, None)["runs_of_another_agent"] == 2


def test_a_partial_run_of_another_agent_is_not_what_next_goes_by(shop):
    run_by(shop, OTHER, "20261230T110000Z-000003", {"a": (P, P, ["refund"])}, partial=True)
    assert coverage.in_partial_runs(shop, whose.agent_id(OURS)) == set()
    assert coverage.in_partial_runs(shop, whose.agent_id(OTHER)) == {"refund"}


def test_another_agents_run_of_an_edited_case_does_not_take_this_ones_result_away(shop):
    # The newest form of a case is the newest this agent ran.
    case = shop / "evals" / "cases" / "a.json"
    ours = shop / ".evals-plus-plus" / "runs" / f"{RUN_1}.json"
    theirs = ours.with_name(f"{RUN_2}.json")
    for path, sha in ((ours, "1" * 64), (theirs, hashlib.sha256(case.read_bytes()).hexdigest())):
        data = json.loads(path.read_text())
        for row in data["results"]:
            row["case_sha256"] = sha
        path.write_text(json.dumps(data))
    canvas = build_canvas(shop, WHEN, None)
    assert (canvas["coverage"]["covered"], canvas["runs_of_another_agent"]) == (1, 1)


def test_report_run_draws_another_commands_file_without_what_the_config_says(
    shop, monkeypatch, capsys
):
    monkeypatch.chdir(shop)
    before = "20261230T093000Z-000003"
    run_by(shop, OTHER, before, {"a": (P, P, [])})
    runs = ".evals-plus-plus/runs/"
    assert run_cli(monkeypatch, "report", "--run", f"{runs}{RUN_1}.json") == 0
    ours = capsys.readouterr().out
    assert "Where it broke" in ours and "coverage" in ours and "another command" in ours
    assert run_cli(monkeypatch, "report", "--run", f"{runs}{RUN_2}.json") == 0
    out = capsys.readouterr().out
    said = " ".join(out.split())
    # The third line on, above everything the file holds.
    assert out.splitlines()[2].startswith("This run is of another command than the one in")
    assert said.index("This run is of another command") < said.index("Top failure")
    assert f"passed both runs in run {before}, not now" in said  # its own run before, not ours
    for theirs_not in ("Where it broke", "steps covered", "Next", "untested", "step:", "refund"):
        assert theirs_not not in out, theirs_not


def test_the_saved_page_says_how_many_were_left_out(shop, monkeypatch, capsys):
    monkeypatch.chdir(shop)
    assert run_cli(monkeypatch, "report", "--write") == 0
    page = (shop / "evals" / "report.html").read_text()
    assert "1 run read, 1 run of another command left out" in page
    assert json.loads((shop / "evals" / "canvas.json").read_text())["runs_of_another_agent"] == 1


def test_a_run_of_0_3_0_names_no_agent_and_still_counts(tmp_path):
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {}})
    run_by(folder, None, RUN_1, {"a": (P, P, ["refund"])})
    canvas = build_canvas(folder, WHEN, None)
    assert (canvas["runs_read"], canvas["runs_of_another_agent"]) == (1, 0)
    assert canvas["coverage"]["covered"] == 2
    assert card_of(folder)["run"]["run_id"] == RUN_1


def test_a_base_of_another_command_is_compared_and_said_to_be_one(agent, monkeypatch, capsys):  # noqa: F811
    set_answers(agent, {"a": PASS, "b": FAIL})
    base = go(monkeypatch, capsys, agent)
    said = "The base ran another command than this run: the same cases are compared."

    def against(data: dict) -> tuple:
        (agent / "base.json").write_text(json.dumps(data))
        out = go(monkeypatch, capsys, agent, "--base", "base.json")
        run_cli(monkeypatch, "run", "--base", "base.json")
        shown = " ".join(capsys.readouterr().out.split())
        return out["code"], out["against_base"]["another_command"], said in shown

    assert against(base) == (0, False, False)
    # A pull request that changes the command: what it breaks still fails the gate.
    cfg = json.loads((agent / "evals-plus-plus.json").read_text())
    cfg["agent"]["command"] += ["--model", "b"]
    put(agent, "evals-plus-plus.json", json.dumps(cfg))
    assert against(base) == (0, True, True)
    set_answers(agent, {"a": FAIL, "b": FAIL})
    assert against(base) == (1, True, True)
    # One that 0.3.0 made names no agent, so nothing can be said.
    assert against({k: v for k, v in base.items() if k != "agent_sha256"}) == (1, None, False)


def test_a_base_of_another_agent_shares_no_case_and_is_still_refused(agent, monkeypatch, capsys):  # noqa: F811
    set_answers(agent, {"a": PASS})
    base = go(monkeypatch, capsys, agent)
    base["agent_sha256"] = whose.agent_id(OTHER)
    base["cases"][0]["input"] = "asked of another agent"
    (agent / "base.json").write_text(json.dumps(base))
    out = go(monkeypatch, capsys, agent, "--base", "base.json")
    assert (out["code"], out["calls"]) == (2, 0)


def test_changed_rests_on_no_run_of_another_agent(agent, monkeypatch, capsys):  # noqa: F811
    set_answers(agent, {"a": PASS, "b": PASS})
    commit(agent)
    first = go(monkeypatch, capsys, agent)["run_id"]
    (made,) = runs_of(agent)
    # A later run of another agent, in which a broke.
    data = json.loads(made.read_text())
    data.update(run_id="29991230T100000Z-000002", agent_sha256=whose.agent_id(OTHER))
    data["verdicts"]["a"] = "FAIL"
    for row in data["results"]:
        row["passed"] = row["passed"] and row["case_key"] != "a"
    made.with_name("29991230T100000Z-000002.json").write_text(json.dumps(data))

    out = go(monkeypatch, capsys, agent, "--changed")
    assert (ran(out), out["runs_of_another_agent"]) == ([], 1)
    assert {c["run_id"] for c in out["left_out"]} == {first}
    assert run_cli(monkeypatch, "run", "--changed") == 0
    assert NOTE in " ".join(capsys.readouterr().out.split())


def test_changed_runs_a_case_only_another_agent_ran(agent, monkeypatch, capsys):  # noqa: F811
    set_answers(agent, {"a": PASS})
    commit(agent)
    go(monkeypatch, capsys, agent)
    (made,) = runs_of(agent)
    made.write_text(
        json.dumps(dict(json.loads(made.read_text()), agent_sha256=whose.agent_id(OTHER)))
    )
    out = go(monkeypatch, capsys, agent, "--changed")
    assert (ran(out), out["runs_of_another_agent"]) == (["a"], 1)


def test_keep_reads_no_run_of_another_agent(agent, monkeypatch, capsys):  # noqa: F811
    drafts = write_drafts(agent, {"d": {"input": "x", "checks": [GOOD]}})
    (agent / "answers.json").write_text(json.dumps({"d": FAIL}))
    go(monkeypatch, capsys, agent, "--cases", drafts)
    cases = engine.load_cases(Path(drafts))
    command = json.loads((agent / "evals-plus-plus.json").read_text())["agent"]["command"]
    assert theirs._result_for(Path(drafts), cases, whose.agent_id(command))["verdicts"]
    with pytest.raises(engine.Stop) as stop:
        theirs._result_for(Path(drafts), cases, whose.agent_id(OTHER))
    assert "1 run of it left out, of another command. Nothing was written." in stop.value.message


def test_fix_reads_no_run_of_another_agent(agent, monkeypatch, capsys):  # noqa: F811
    set_answers(agent, {"a": FAIL})
    commit(agent)
    go(monkeypatch, capsys, agent)
    assert run_cli(monkeypatch, "fix", "--count") == 0
    assert "TO FIX (1)" in capsys.readouterr().out
    (made,) = runs_of(agent)
    made.write_text(
        json.dumps(dict(json.loads(made.read_text()), agent_sha256=whose.agent_id(OTHER)))
    )
    assert fix.Plan().to_fix() == []
    assert run_cli(monkeypatch, "fix", "--count") == 0
    out = capsys.readouterr().out
    assert "To fix: none." in out
    assert "Left out: 1 run of another command, kept but not counted. To test this one:" in out


def test_pointing_the_config_at_another_agent_and_back(agent, monkeypatch, capsys):  # noqa: F811
    set_answers(agent, {"a": PASS})
    go(monkeypatch, capsys, agent)
    cfg = json.loads((agent / "evals-plus-plus.json").read_text())

    def covered() -> tuple:
        run_cli(monkeypatch, "coverage", "--json")
        said = json.loads(capsys.readouterr().out)
        return said["coverage"]["state"], said["runs_of_another_agent"]

    assert covered() == ("measured", 0)
    other = dict(cfg["agent"], command=[*cfg["agent"]["command"], "--other"])
    put(agent, "evals-plus-plus.json", json.dumps({"agent": other}))
    assert covered() == ("not tested yet", 1)
    back = {"tools": cfg["agent"]["tools"], "command": cfg["agent"]["command"]}
    put(agent, "evals-plus-plus.json", json.dumps({"agent": back}, indent=4))
    assert covered() == ("measured", 0)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
@pytest.mark.parametrize(
    ("args", "pipe"),
    [
        (("report",), "runs/zzz.json"),
        (("coverage",), "runs/zzz.json"),
        (("run", "--changed", "--json"), "runs/zzz.json"),
        (("fix", "--count"), "runs/zzz.json"),
        (("report", "--write"), "fixes/zzz.json"),
        (("coverage",), "agents.json"),
        (("report",), "agents.json"),
    ],
)
def test_a_pipe_among_the_files_kept_is_passed_over(agent, monkeypatch, capsys, args, pipe):  # noqa: F811
    set_answers(agent, {"a": PASS})
    commit(agent)
    go(monkeypatch, capsys, agent)
    path = agent / ".evals-plus-plus" / pipe
    path.parent.mkdir(exist_ok=True)
    os.mkfifo(path)
    code = "import sys; from evals_plus_plus.cli import main; sys.exit(main())"
    # In a process of its own: a wait here would be a timeout, not a hung test run.
    done = subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=agent,
        capture_output=True,
        env=dict(os.environ, PYTHONPATH=str(Path(whose.__file__).parent.parent)),
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
