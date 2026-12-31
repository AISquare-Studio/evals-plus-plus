"""The canvas: each agent's steps with the facts known about each (the cases that reach it, its
calls, its pass counts) and what changed since the run before. `build_canvas` reads a folder and
writes nothing; `diagram` is the step map; `report` is `evals++ report`, which prints the
scorecard.

Holds no agent answer, input text or check's seen text: case names, verdicts, counts, tool
names, builds and next steps only. Raw answers stay in .evals-plus-plus/runs/.
"""

from __future__ import annotations

import datetime
import json
import math
import posixpath
import re
import shlex
import subprocess
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import coverage, gitcall, rounds, save, screens
from evals_plus_plus.engine import (
    REPEATS,
    Refused,
    Stop,
    _halt,
    _strict,
    id_order,
    load_agent,
    load_cases,
    say,
)
from evals_plus_plus.look import Look, cells

SCHEMA = 2
# Wilson's 95% interval: the z of a two-sided 95% normal interval.
Z95 = 1.96
# low * n and high * n can land a hair off a whole number, which must round to itself.
_EPS = 1e-9
SCRIPT_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".rb")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
# A wrapper's comment may name an agent it does not run. In JavaScript a mark counts anywhere
# outside quotes and regular expressions, as `"cases/*.json"` is code; elsewhere only at a line's
# start or after a space, as `10 // 2` is code. Newlines stay, for `^` matches.
SLASH_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
SLASH_RUNNERS = ("node", "deno", "bun")
# A regular expression starts only after one of these marks, since after a word or a line break
# `/` may divide; a mark right after a backslash is one's escaped slash, as in /^https?:\/\//.
_SLASH_COMMENT = re.compile(
    r"(?P<code>\"(?:\\.|[^\"\\\n])*\"?|'(?:\\.|[^'\\\n])*'?|`(?:\\.|[^`\\])*`?"
    r"|[(,=:\[!&|?{};>}][ \t]*/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/)"
    r"|(?<!\\)(?://[^\n]*|/\*.*?\*/)|\A#![^\n]*",
    re.S,
)
# No Python or shell line starts with // or /*.
_HASH_COMMENT = re.compile(r"(?:^|(?<=\s))#[^\n]*|^[ \t]*(?://[^\n]*|/\*.*?\*/)", re.S | re.M)
# A wrapper is a short script; a bigger file named in the command is not read for agent names.
WRAPPER_BYTES = 256 * 1024


def wilson(passed: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson's score interval for `passed` of `n`, as two shares from 0 to 1; None for n 0."""
    if n <= 0:
        return None
    p, z2 = passed / n, z * z
    middle = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, middle - half), min(1.0, middle + half)


def case_range(passed: int, n: int) -> list[int] | None:
    """The Wilson 95% interval in whole cases, rounded outward: [low, high]; None for 0 cases."""
    shares = wilson(passed, n)
    if shares is None:
        return None
    low, high = shares
    return [max(0, math.floor(low * n + _EPS)), min(n, math.ceil(high * n - _EPS))]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _owned(case: dict) -> bool:
    owner = case.get("owner")
    return isinstance(owner, str) and bool(owner.strip())


class _Run:
    """One result file, cut down to what the canvas reads: each current case's verdict, the
    tools each case reported calling, the cases that ran at all, the ones that broke, the sha256
    of each case as it was then, and whether it is a round of drafts (`rounds`)."""

    def __init__(
        self,
        run_id: str,
        build: str | None,
        verdicts: dict,
        called: dict,
        counts: dict,
        ran: set[str],
        broke: set[str],
        forms: dict[str, str],
        drafts: bool = False,
    ):
        self.run_id, self.build, self.verdicts, self.called = run_id, build, verdicts, called
        self.counts, self.ran, self.broke, self.forms = counts, ran, broke, forms
        self.drafts = drafts

    def calls(self, tool: str, keys: list[str]) -> int:
        """How many calls to `tool` the cases in `keys` reported in this run, both repeats."""
        return sum(self.counts.get(k, {}).get(tool, 0) for k in keys)

    def without(self, keys: set[str]) -> _Run:
        """The run as if these cases had not been in it."""

        def rest(held: dict) -> dict:
            return {k: v for k, v in held.items() if k not in keys}

        held = [rest(d) for d in (self.verdicts, self.called, self.counts)]
        ran, broke = self.ran - keys, self.broke - keys
        return _Run(self.run_id, self.build, *held, ran, broke, rest(self.forms), self.drafts)


def _read_run(path: Path, saved: dict[str, tuple]) -> _Run | None:
    """A result file's verdicts for the saved cases, `rounds.hashed`'s, from its rows: PASS when
    both repeats passed, FAIL when both failed, FLIP when one did. A case cut short by a stop has
    none. A case broke when it failed both, when the run says one run was enough (a leak or an
    act), or when the round stopped at it, since a tool may have acted for real there. None when
    the file is not a result file, or is a partial run's (`evals++ run --changed`): its counts
    would read as the whole agent's."""
    try:
        data = _strict(path.read_bytes())
    except (OSError, ValueError):
        return None
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list) or data.get("partial") not in (None, False):
        return None
    data = rounds.count(data, saved)
    rows = data["results"]
    run_id = data.get("run_id")
    run_id = run_id if isinstance(run_id, str) and run_id else path.stem
    build = data.get("build") if isinstance(data.get("build"), str) else None
    passed: dict[str, dict[int, bool]] = {}
    called: dict[str, set[str]] = {}
    counts: dict[str, dict[str, int]] = {}
    forms: dict[str, str] = {}
    for row in rows:
        key = row.get("case_key") if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in saved:
            continue
        if isinstance(row.get("case_sha256"), str):
            forms[key] = row["case_sha256"]
        repeat, ok = row.get("repeat"), row.get("passed")
        if isinstance(repeat, int) and not isinstance(repeat, bool) and isinstance(ok, bool):
            passed.setdefault(key, {})[repeat] = ok
        calls = row.get("tool_calls")
        for call in calls if isinstance(calls, list) else []:
            name = call.get("name") if isinstance(call, dict) else None
            if isinstance(name, str):
                called.setdefault(key, set()).add(name)
                by_tool = counts.setdefault(key, {})
                by_tool[name] = by_tool.get(name, 0) + 1
    verdicts = {}
    for key, by_repeat in passed.items():
        if all(r in by_repeat for r in range(REPEATS)):
            both = [by_repeat[r] for r in range(REPEATS)]
            verdicts[key] = "PASS" if all(both) else "FAIL" if not any(both) else "FLIP"
    ran = passed.keys() | called.keys()
    once = data.get("broke_in_one_run")
    broke = {k for k in once if isinstance(k, str)} if isinstance(once, list) else set()
    broke |= {k for k, verdict in verdicts.items() if verdict == "FAIL"}
    if data.get("stopped") and isinstance(rows[-1] if rows else None, dict):
        last = rows[-1].get("case_key")
        broke |= {last} if isinstance(last, str) else set()
    drafts = rounds.of_round(data)
    return _Run(run_id, build, verdicts, called, counts, ran, broke & ran, forms, drafts)


def _read_runs(folder: Path, saved: dict[str, tuple]) -> tuple[list[_Run], int]:
    """Every run read, newest first by run id, and how many there were: a round of drafts is one
    only when a row of it counts for a saved case."""
    found = []
    runs_dir = folder / ".evals-plus-plus" / "runs"
    for path in sorted(runs_dir.glob("*.json")) if runs_dir.is_dir() else []:
        run = _read_run(path, saved)
        if run is not None and (run.ran or not run.drafts):
            found.append((id_order(run.run_id), path.name, run))
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [run for _, _, run in found], len(found)


def _whole(runs: list[_Run]) -> list[_Run]:
    """The runs of the saved cases, newest first, each with what the rounds after it say of the
    cases they ran: a round is never the latest run of the rest (`rounds.whole`)."""
    out = []
    for picture in rounds.whole([run for run in runs if run.ran], lambda run: run.drafts):
        by = rounds.named_by(picture, lambda run: run.drafts)
        verdicts: dict[str, str] = {}
        counts: dict[str, dict[str, int]] = {}
        for run in picture:
            for key in run.ran - verdicts.keys():
                if key in run.verdicts:
                    verdicts[key], counts[key] = run.verdicts[key], run.counts.get(key, {})
                else:  # Cut short by a stop: it has calls and no verdict.
                    counts.setdefault(key, run.counts.get(key, {}))
        out.append(_Run(by.run_id, by.build, verdicts, {}, counts, set(counts), set(), {}))
    return out


def _newest_forms(runs: list[_Run], saved: dict[str, tuple]) -> list[_Run]:
    """The runs, newest first, with a case left out of each that ran another form of it than the
    newest run that holds it: what a case reached before it was edited counts only until it has
    run again. `saved` is `rounds.hashed`'s, with the two hashes of the case as it is saved now,
    which are one form. A result that does not say what the case was counts."""
    newest: dict[str, tuple] = {}
    for run in runs:
        for key, sha in run.forms.items():
            hashes = saved[key][0]
            newest.setdefault(key, hashes if sha in hashes else (sha,))
    out = []
    for run in runs:
        old = {key for key, sha in run.forms.items() if sha not in newest[key]}
        out.append(run.without(old) if old else run)
    return out


def _agent_rows(folder: Path) -> list[dict]:
    """The agents the analysis saved, in its order; none when it saved no list or a broken one,
    since the list is optional."""
    try:
        data = _strict((folder / ".evals-plus-plus" / "agents.json").read_bytes())
    except (OSError, ValueError):
        return []
    rows = data.get("rows") if isinstance(data, dict) else None
    out, seen = [], set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("kind") != "agent":
            continue
        name = row.get("name")
        if isinstance(name, str) and name.strip() and name not in seen:
            seen.add(name)
            out.append({"name": name, "path": row.get("path")})
    return out


def _same_file(folder: Path, word: str, path: object) -> bool:
    if not isinstance(path, str) or not path:
        return False
    try:
        return (folder / word).resolve() == (folder / path).resolve()
    except (OSError, RuntimeError, ValueError):
        return False


def _blank(match: re.Match) -> str:
    """A comment as its newlines alone; a match in the `code` group as it is."""
    said = match.group()
    return said if match.lastgroup == "code" else "\n" * said.count("\n")


def _slash_marks(path: Path, text: str) -> bool:
    """The wrapper is JavaScript or TypeScript: by its name's ending, or by a first line that runs
    node, deno or bun."""
    if path.suffix in SLASH_SUFFIXES:
        return True
    first = text.split("\n", 1)[0]
    words = first[2:].split() if first.startswith("#!") else []
    if words and posixpath.basename(words[0]) == "env":
        words = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
    return bool(words) and posixpath.basename(words[0]) in SLASH_RUNNERS


def _wrapper_texts(folder: Path, command: list[str]) -> list[str]:
    """The text, comments taken out, of each file in the folder that a word of the command
    names: the wrapper."""
    texts, inside = [], folder.resolve()
    for word in command:
        try:
            path = (folder / word).resolve()
            path.relative_to(inside)
            if path.is_file() and path.stat().st_size <= WRAPPER_BYTES:
                text = path.read_bytes().decode("utf-8", "replace")
                marks = _SLASH_COMMENT if _slash_marks(path, text) else _HASH_COMMENT
                texts.append(marks.sub(_blank, text))
        except (OSError, RuntimeError, ValueError):
            continue
    return texts


def _rel(path: object) -> str:
    if not isinstance(path, str) or not path.strip():
        return ""
    return posixpath.normpath(path.strip().replace("\\", "/"))


def _names(text: str, path: object) -> bool:
    """`text` names the file or folder at `path`: the path as a whole word, or, for a Python file,
    its module after `import`, `from` or `-m`. A bare word such as "agent" is too common to
    count."""
    rel = _rel(path)
    if not rel:
        return False
    # A folder with no slash or dot in its name counts only as a folder: "app/", not "app".
    tail = "/" if "/" not in rel and "." not in rel else r"(?![\w-])"
    if re.search(rf"(?<![\w-]){re.escape(rel)}{tail}", text):
        return True
    if not rel.endswith(".py") or rel.startswith("../"):
        return False
    module = re.escape(rel[: -len(".py")].replace("/", "."))
    said = rf"(?:^[ \t]*(?:from|import)[ \t]+|-m[ \t]+|import_module\([\"']){module}(?![\w.])"
    return re.search(said, text, re.MULTILINE) is not None


def _changes_into(text: str, path: object) -> bool:
    """`text` has a shell line change into the folder at `path` with `cd`, written with no slash
    after it."""
    rel = _rel(path)
    cd = rf"(?:^|[\s;&|(])cd[ \t]+(?:\./)?{re.escape(rel)}/?(?=$|[\s;&|)])"
    return bool(rel) and re.search(cd, text, re.MULTILINE) is not None


def _named(texts: list[str], row: dict, rows: list[dict], says=_names) -> bool:
    """`row` is named, as `says` reads it, in one of `texts` other than inside a longer saved
    path ending in its own, as root `agent.py` is inside `vendor/agent.py`."""
    own = _rel(row["path"])
    longer = [p for p in (_rel(r["path"]) for r in rows if r is not row) if p.endswith("/" + own)]
    for text in texts:
        for path in longer:
            text = text.replace(path, " ")
        if says(text, row["path"]):
            return True
    return False


def _bare_name(path: str) -> str:
    """The file's name with a script suffix taken off: `support-bot` for `dist/support-bot.js`."""
    name = Path(path).name
    for suffix in SCRIPT_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def _script(command: list[str]) -> str:
    """The script the command runs: its last word that is no flag, or, for `sh -c '<line>'`, the
    line's last word with a script's suffix, else its last word that is no flag or operator."""
    words = [w for w in command[1:] if not w.startswith("-")] or command
    flags = [i for i, w in enumerate(command[1:-1], 1) if re.fullmatch(r"-[a-z]*c[a-z]*", w)]
    if Path(command[0]).name not in SHELLS or not flags:
        return words[-1]
    line = command[flags[0] + 1]
    try:
        parts = shlex.split(line)
    except ValueError:
        parts = line.split()
    parts = [w for w in parts if not w.startswith("-") and w.strip("&|;()")]
    scripts = [w for w in parts if w.endswith(SCRIPT_SUFFIXES)]
    return (scripts or parts or [line])[-1]


def _wired(folder: Path, command: list[str], rows: list[dict]) -> tuple[str, int | None]:
    """The wired agent's name and its row: the saved agent whose path is a word of the command;
    else the one row the command or the wrapper it runs names; else, when it names none, the one
    row whose folder it changes into with `cd`; else the one row whose file has the script's
    name, as a source file has its built file's; else the only row; else the command's script
    with its suffix taken off, and then no row is the wired agent."""
    for i, row in enumerate(rows):
        if any(_same_file(folder, word, row["path"]) for word in command):
            return row["name"], i
    texts = [" ".join(command), *_wrapper_texts(folder, command)]
    # A line may `cd` through another agent's folder on its way to the one it runs.
    for says in (_names, _changes_into):
        named = [i for i, row in enumerate(rows) if _named(texts, row, rows, says)]
        if len(named) == 1:
            return rows[named[0]]["name"], named[0]
        if named:
            break
    script = _bare_name(_script(command))
    same = [
        i
        for i, row in enumerate(rows)
        if isinstance(row["path"], str) and _bare_name(row["path"].rstrip("/\\")) == script
    ]
    if len(same) == 1:
        return rows[same[0]]["name"], same[0]
    if len(rows) == 1:
        return rows[0]["name"], 0
    return script, None


def _tally(run: _Run | None, keys: list[str]) -> dict | None:
    if run is None:
        return None
    seen = [run.verdicts[k] for k in keys if k in run.verdicts]
    return {
        "run_id": run.run_id,
        "build": run.build,
        "cases": len(seen),
        "passed_both": seen.count("PASS"),
        "failed_both": seen.count("FAIL"),
        "flipped": seen.count("FLIP"),
    }


def _step_run(tally: dict | None) -> dict | None:
    if tally is None:
        return None
    out = {k: tally[k] for k in ("run_id", "build", "passed_both", "failed_both", "flipped")}
    out["range"] = case_range(tally["passed_both"], tally["cases"])
    return out


def _change(latest: _Run | None, previous: _Run | None, keys: list[str]) -> dict | None:
    """Latest against previous: the change in passed-both count, the cases that went to PASS
    from FAIL or FLIP and the ones that left PASS, and the two builds."""
    if latest is None or previous is None:
        return None
    now, before = _tally(latest, keys), _tally(previous, keys)
    both = [k for k in keys if k in latest.verdicts and k in previous.verdicts]
    return {
        "passed_both": now["passed_both"] - before["passed_both"],
        "improved": sorted(
            k for k in both if previous.verdicts[k] != "PASS" and latest.verdicts[k] == "PASS"
        ),
        "regressed": sorted(
            k for k in both if previous.verdicts[k] == "PASS" and latest.verdicts[k] != "PASS"
        ),
        "from_build": previous.build,
        "to_build": latest.build,
    }


def _need(facts: dict) -> int | None:
    """What the step lacks first, for the order of the next steps: 0 a case that reaches it, 1 a
    second run to compare, 2 an owner or a case left out of the latest run; None for nothing."""
    if not facts["cases"]:
        return 0
    if facts["runs"] < 2:
        return 1
    if facts["owners_missing"] or facts["not_in_latest"]:
        return 2
    return None


def _why_and_next(kind: str, name: str, agent: str, facts: dict) -> tuple[str, dict | None]:
    n, runs, need = facts["cases"], facts["runs"], _need(facts)
    no_owner, missed = facts["owners_missing"], facts["not_in_latest"]
    if need == 0:
        why = "no saved case yet" if kind == "reply" else f"no case reaches {name}"
        return why, {
            "text": "Draft hard inputs that reach it",
            "command": f"/evals++ break {agent}",
        }
    parts = [_plural(n, "case")]
    if need == 1:
        parts.append("not run yet" if runs == 0 else "one run so far")
    if no_owner:
        parts.append(f"{no_owner} with no owner")
    if need == 2 and missed:
        parts.append(f"{missed} not in the latest run")
    if need is None:
        parts.append("each with an owner, all in the latest run")
    why = ", ".join(parts)
    if need == 1:
        text = "Run the saved cases" + (" again to compare" if runs else "")
        return why, {"text": text, "command": "/evals++ run"}
    if need == 2 and no_owner:
        return why, {"text": "Add an owner to each case on this step", "command": None}
    if need == 2:
        return why, {
            "text": "Run the saved cases again so each one runs",
            "command": "/evals++ run",
        }
    return why, None


def _step(
    sid: str, kind: str, name: str, entry: dict | None, keys: list[str], cases: dict, runs: list
) -> tuple[dict, list, dict]:
    on = [r for r in runs if any(k in r.verdicts for k in keys)]
    latest, previous = [*on, None, None][:2]
    facts = {
        "cases": len(keys),
        "runs": len(on),
        "owners_missing": sum(1 for k in keys if not _owned(cases[k])),
        "not_in_latest": sum(1 for k in keys if latest is None or k not in latest.verdicts),
    }
    step = {
        "id": sid,
        "kind": kind,
        "name": name,
        "mode": None if entry is None else ("mocked" if "mock" in entry else "real"),
        "changes": None if entry is None else entry["changes"],
        "why": "",
        "cases": len(keys),
        "runs": len(on),
        "calls": None if kind == "reply" or latest is None else latest.calls(name, keys),
        "owners_missing": facts["owners_missing"],
        "not_in_latest": facts["not_in_latest"],
        "latest": _step_run(_tally(latest, keys)),
        "previous": _step_run(_tally(previous, keys)),
        "change": _change(latest, previous, keys),
        "next": None,
    }
    return step, [latest, previous], facts


def _unwired(name: str) -> dict:
    step = {
        "id": "reply",
        "kind": "reply",
        "name": "reply",
        "mode": None,
        "changes": None,
        "why": "not wired, so no case can reach it",
        "cases": 0,
        "runs": 0,
        "calls": None,
        "owners_missing": 0,
        "not_in_latest": 0,
        "latest": None,
        "previous": None,
        "change": None,
        "next": {"text": "Wire it with a break round", "command": f"/evals++ break {name}"},
    }
    agent = {"name": name, "wired": False, "steps": [step]}
    agent.update(latest_run=None, previous_run=None, change=None)
    return agent


def _next_items(agents: list[dict], needs: dict) -> list[dict]:
    """One item for each step that lacks something: what it lacks first (see `_need`), then in
    the canvas's order. `needs` maps each step's (agent, step) place to its need."""
    found = []
    for a_i, agent in enumerate(agents):
        for s_i, step in enumerate(agent["steps"]):
            if step["next"] is None:
                continue
            label = f"{agent['name']} reply" if step["kind"] == "reply" else step["name"]
            missing, n = step["owners_missing"], step["cases"]
            if not agent["wired"]:
                text = f"{agent['name']}: {step['why']}"
            elif needs[(a_i, s_i)] == 0 and step["kind"] == "tool":
                text = f"{step['name']}: no case reaches it"
            elif step["next"]["command"] is None and n == 1:
                text = f"{label}: add an owner to its case"
            elif step["next"]["command"] is None:
                which = "each" if missing == n else str(missing)
                text = f"{label}: add an owner to {which} of its {n} cases"
            else:
                text = f"{label}: {step['why']}"
            found.append((needs[(a_i, s_i)], a_i, s_i, text, step["next"]["command"]))
    found.sort(key=lambda t: t[:3])
    return [{"n": i, "text": t, "command": c} for i, (_, _, _, t, c) in enumerate(found, 1)]


def build_canvas(
    folder: Path, generated_at: str, build: str | None, own: dict | None = None
) -> dict:
    """The canvas of `folder` as a dict, canvas.json schema 1. Reads evals-plus-plus.json,
    evals/cases/, .evals-plus-plus/runs/ and .evals-plus-plus/agents.json, and the repo's own
    tests for the tools they name unless `own`, `coverage.own_evals`'s, is given; writes nothing.
    Raises Stop (or Refused) on a config or case file a run would refuse."""
    agent_cfg = load_agent(folder / "evals-plus-plus.json", program=False)
    case_dir = folder / "evals" / "cases"
    loaded = load_cases(case_dir) if case_dir.is_dir() else []
    cases = {key: case for key, _, case, _ in loaded}
    keys = sorted(cases)
    saved = rounds.hashed(loaded)
    runs, runs_read = _read_runs(folder, saved)
    rows = _agent_rows(folder)
    name, row_i = _wired(folder, agent_cfg["command"], rows)

    # Which steps a case reaches, here and in the coverage, is what its newest form reached.
    reached = _newest_forms(runs, saved)
    reaches: dict[str, set[str]] = {}
    for run in reached:
        for key, tools in run.called.items():
            reaches.setdefault(key, set()).update(tools)
    plan = [("reply", "reply", "reply", None, keys)]
    for tool, entry in agent_cfg["tools"].items():
        on = [k for k in keys if tool in reaches.get(k, ())]
        plan.append((f"tool:{tool}", "tool", tool, entry, on))
    steps, reply_runs, needs, runs = [], None, {}, _whole(runs)
    for sid, kind, step_name, entry, on in plan:
        step, pair, facts = _step(sid, kind, step_name, entry, on, cases, runs)
        step["why"], step["next"] = _why_and_next(kind, step_name, name, facts)
        needs[(0, len(steps))] = _need(facts)
        steps.append(step)
        if kind == "reply":
            reply_runs = pair
    wired = {
        "name": name,
        "wired": True,
        "steps": steps,
        "latest_run": _tally(reply_runs[0], keys),
        "previous_run": _tally(reply_runs[1], keys),
        "change": steps[0]["change"],
    }
    agents = [wired] + [_unwired(r["name"]) for i, r in enumerate(rows) if i != row_i]
    for a_i in range(1, len(agents)):
        needs[(a_i, 0)] = 0
    return {
        "tool": "evals-plus-plus",
        "schema": SCHEMA,
        "version": VERSION,
        "generated_at": generated_at,
        "repo": folder.resolve().name,
        "build": build,
        "pass_rate": pass_rate(wired["latest_run"]),
        "coverage": coverage.read(
            folder,
            name,
            list(agent_cfg["tools"]),
            reached,
            own or coverage.own_evals(folder, agent_cfg),
        ),
        "agents": agents,
        "next": _next_items(agents, needs),
        "runs_read": runs_read,
    }


def pass_rate(tally: dict | None) -> dict | None:
    """A run's honest counts: passed both runs, and passed at least once (both, or one of the
    two). None before the first run."""
    if tally is None or not tally["cases"]:
        return None
    return {
        "run_id": tally["run_id"],
        "cases": tally["cases"],
        "passed_both": tally["passed_both"],
        "passed_at_least_once": tally["passed_both"] + tally["flipped"],
    }


def head_build(folder: Path) -> str | None:
    """The folder's git short sha, or None outside git or before the first commit."""
    try:
        done = gitcall.run(
            ["rev-parse", "--short", "HEAD"],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    sha = done.stdout.strip()
    return sha if done.returncode == 0 and sha else None


def read_canvas(folder: Path, own: dict | None = None) -> dict:
    """The canvas as of now: build_canvas with this moment's local time and HEAD's short sha."""
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    return build_canvas(folder, now, head_build(folder), own)


# The step map: boxes BOX wide with GAP between them, rows of at most three, so three fit 80.
BOX, GAP, INDENT, PER_ROW, MAX_WIDTH = 22, 4, 2, 3, 80
TEXT = BOX - 4
# The line from the reply box runs down the first gap, clear of every box in every row.
TRUNK = INDENT + BOX + GAP // 2 - 1
JOIN = {
    (True, False, True, True): "box_b",
    (True, True, True, True): "box_x",
    (True, False, True, False): "box_br",
    (True, False, False, True): "box_bl",
    (True, True, True, False): "box_r",
    (True, True, False, True): "box_l",
    (False, True, False, True): "box_tl",
    (False, True, True, False): "box_tr",
    (False, True, True, True): "box_t",
}


class _Grid:
    """Lines of cells, each a character and its colour token; a wide character's second cell is
    empty, so every column lines up."""

    def __init__(self):
        self.lines: list[list[tuple[str, str | None]]] = []

    def put(self, row: int, col: int, text: str, token: str | None = None) -> None:
        while len(self.lines) <= row:
            self.lines.append([])
        line = self.lines[row]
        for ch in text:
            w = cells(ch)
            if w == 0 and col > 0:
                line[col - 1] = (line[col - 1][0] + ch, line[col - 1][1])
                continue
            while len(line) < col + w:
                line.append((" ", None))
            line[col] = (ch, token)
            if w == 2:
                line[col + 1] = ("", token)
            col += w

    def render(self, look: Look) -> list[str]:
        out = []
        for line in self.lines:
            cells_ = list(line)
            while cells_ and cells_[-1] == (" ", None):
                cells_.pop()
            text, run, token = "", "", None
            for ch, tok in cells_:
                if tok != token and run:
                    text += look.paint(token, run) if token else run
                    run = ""
                token = tok
                run += ch
            text += look.paint(token, run) if token and run else run
            out.append(text)
        return out


def _fit(look: Look, text: str, room: int) -> str:
    """Text cut to `room` cells with the cut mark: a box cannot grow, even piped."""
    if cells(text) <= room:
        return text
    mark, kept = look.g("cut"), ""
    for ch in text:
        if cells(kept + ch) > room - cells(mark):
            break
        kept += ch
    return kept + mark


def _box(
    look: Look, grid: _Grid, row: int, col: int, lines: list, dashed: bool, top_in: bool, out: bool
) -> None:
    """One box of four lines at (row, col): an arrow into its top when `top_in`, a line out of
    its bottom when `out`. Dashed: a step no case reached."""
    g = look.g
    h, v = (g("box_dh"), g("box_dv")) if dashed else (g("box_h"), g("box_v"))
    edge = "dim" if dashed else None
    mid = BOX // 2
    top = g("box_tl") + h * (BOX - 2) + g("box_tr")
    bottom = g("box_bl") + h * (BOX - 2) + g("box_br")
    if top_in:
        top = top[:mid] + g("box_in") + top[mid + 1 :]
    if out:
        bottom = bottom[:mid] + g("box_t") + bottom[mid + 1 :]
    grid.put(row, col, top, edge)
    for i, parts in enumerate(lines, 1):
        grid.put(row + i, col, v + " ", edge)
        at = col + 2
        for text, token in parts:
            text = _fit(look, text, TEXT - (at - col - 2))
            grid.put(row + i, at, text, token)
            at += cells(text)
        grid.put(row + i, col + BOX - 2, " " + v, edge)
    grid.put(row + len(lines) + 1, col, bottom, edge)


def _per_row(width: int) -> int:
    return max(1, min(PER_ROW, (width - INDENT + GAP) // (BOX + GAP)))


def diagram(look: Look, boxes: list[dict], width: int) -> list[str]:
    """The step map: the reply box (`boxes[0]`) under its input, then a box for each tool in
    rows, each joined to the reply. A box is its four lines of (text, colour token) parts and
    whether it is dashed, for a step no case reached."""
    grid, g = _Grid(), look.g
    reply, tools = boxes[0], boxes[1:]
    grid.put(0, TRUNK - 2, "input", "dim")
    grid.put(1, TRUNK, g("box_v"))
    _box(look, grid, 2, TRUNK - BOX // 2, reply["lines"], reply["dashed"], True, bool(tools))
    k = _per_row(width)
    rows = [tools[i : i + k] for i in range(0, len(tools), k)]
    row = 8
    for r, group in enumerate(rows):
        more = r < len(rows) - 1
        centres = [INDENT + i * (BOX + GAP) + BOX // 2 for i in range(len(group))]
        left, right = min([*centres, TRUNK]), max([*centres, TRUNK])
        for col in range(left, right + 1):
            if col == TRUNK:
                key = (True, more, col > left, col < right)
            elif col in centres:
                key = (False, True, col > left, col < right)
            else:
                grid.put(row, col, g("box_h"))
                continue
            grid.put(row, col, g(JOIN.get(key, "box_v")))
        for i, box in enumerate(group):
            col = INDENT + i * (BOX + GAP)
            _box(look, grid, row + 1, col, box["lines"], box["dashed"], True, False)
        if more:
            for line in range(row + 1, row + 8):
                grid.put(line, TRUNK, g("box_v"))
        row += 8
    return grid.render(look)


def next_lines(look: Look, items: list[dict]) -> list[str]:
    """The numbered next steps, each with its command when it has one."""
    out = [look.paint("strong", "Next")]
    if not items:
        return out + look.prose("  ", "nothing: every step has cases, owners and two runs", 2)
    numw, arrow = len(str(len(items))), look.g("arrow")
    for item in items:
        lead = f"  {str(item['n']).rjust(numw)}  "
        cmd = item["command"]
        one = lead + item["text"] + (f"  {arrow}  {cmd}" if cmd else "")
        if cells(one) <= look.width:
            text = lead + item["text"]
            out.append(text + (f"  {arrow}  " + look.paint("strong", cmd) if cmd else ""))
            continue
        out += look.prose(lead, item["text"], len(lead))
        if cmd:
            out.append(" " * len(lead) + f"{arrow} " + look.paint("strong", cmd))
    return out


def report(
    as_json: bool = False,
    no_color: bool = False,
    write: bool = False,
    commit: bool = False,
    run_file: str | None = None,
    badge: str | None = None,
) -> int:
    """`evals++ report`: the scorecard of the current folder on stdout: the latest run of the
    saved cases, or with `run_file` that result file whole. With --json, the canvas.json dict.
    Writes nothing unless `write` (evals/) or `commit` (evals/, then its branch); `badge` is what
    the coverage badge is to say from then on. Exit 2, as a run is, with no config or a result
    file it cannot read."""
    # The scorecard reads the canvas, so it is loaded only when drawn.
    from evals_plus_plus import scorecard

    err_look = Look.for_stream(sys.stderr, as_json, no_color)
    if not Path("evals-plus-plus.json").is_file():
        missing = ["no evals-plus-plus.json here: it says how to call your agent"]
        say(screens.empty(err_look, VERSION, missing), sys.stderr)
        return 2
    try:
        canvas = read_canvas(Path("."))
        canvas["coverage"]["badge"] = badge or canvas["coverage"]["badge"]
        card = scorecard.read_card(Path("."), canvas, run_file)
    except Refused as refused:
        return _halt(err_look, as_json, 2, refused.message, refused.hint)
    except Stop as stop:
        say(screens.error(err_look, stop.message, stop.hint), sys.stderr)
        return 2
    if as_json:
        say(json.dumps(canvas, indent=2))
        return 0
    look = Look.for_stream(sys.stdout, False, no_color)
    drawn = scorecard.draw(look, card)
    if write or commit:
        return save.write_and_commit(look, drawn, canvas, commit, no_color, card)
    say(drawn)
    return 0
