"""`evals++ run --base FILE` and `--max-calls N`: a run as a gate.

Against a run on the base branch, the gate fails only on what the change broke: a case that did
not break there and fails both runs here, or any leak or forbidden call, as a run always fails.
"""

from __future__ import annotations

from pathlib import Path

from evals_plus_plus import rounds
from evals_plus_plus.engine import REPEATS, Refused, Twice, _strict, _where

VERDICTS = ("PASS", "FAIL", "FLIP")
# The four the gate names on every run, then two it names only when there are some.
NAMED = ("new_failure", "still_failing", "flip", "new")
ROWS = (*NAMED, "not_in_this_run", "leaked_or_acted")
MAKE_IT = "Make it with evals++ run --json on the base branch, in this folder. Exit 2."


def cap(max_calls: int | None, total: int, drafts: bool) -> None:
    """Refuse, before any call, a run that needs more calls than `max_calls`."""
    need = REPEATS * total
    if max_calls is None or need <= max_calls:
        return
    noun = ("input" if drafts else "case") + ("" if total == 1 else "s")
    raise Refused(
        f"This run needs {need} calls ({total} {noun}, each run twice), more than "
        f"--max-calls {max_calls}. Nothing ran.",
        "Raise --max-calls, or run fewer cases with --cases. Exit 2.",
    )


def _lacks(case: object) -> str:
    """The first key a base case lacks, or '' when it has all the gate reads."""
    if not isinstance(case, dict) or not isinstance(case.get("case_key"), str):
        return "case_key"
    if "input" not in case:
        return "input"
    if case.get("verdict") not in VERDICTS:
        return "verdict"
    return "" if isinstance(case.get("survived"), bool) else "survived"


def read_base(path: str, cases: list[tuple[str, bytes, dict, int]]) -> dict:
    """The base run's cases by name, read from its `--json` output. Refused, before any call,
    when the file cannot be read, is not that output, or shares no case with this run."""

    def refuse(why: str) -> Refused:
        return Refused(f"The base file {path} {why}. Nothing ran.", MAKE_IT)

    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        raise refuse(f"cannot be read: {e.strerror or e}") from None
    try:
        data = _strict(raw)
    except Twice as e:
        raise refuse(f'has the key "{e.key}" twice') from None
    except ValueError as e:
        raise refuse(f"is not valid JSON{_where(e)}") from None
    if not isinstance(data, dict) or data.get("tool") != "evals-plus-plus":
        raise refuse("is not the --json output of evals++ run")
    if "exit" in data:
        # A refusal or a stop prints one object with its exit code and no cases.
        raise refuse(f"is from a run that stopped before any result (exit {data['exit']})")
    if data.get("partial"):
        # The cases it left out would read as new here, and a new case never fails the gate.
        raise refuse("is from a partial run: evals++ run --changed left cases out")
    if not isinstance(data.get("cases"), list):
        raise refuse("is not the --json output of evals++ run: it has no cases list")
    was: dict[str, dict] = {}
    for i, c in enumerate(data["cases"], 1):
        lacks = _lacks(c)
        if lacks:
            raise refuse(f"is not the --json output of evals++ run: case {i} has no {lacks}")
        if c["case_key"] in was:
            raise refuse(f"names the case {c['case_key']} twice")
        was[c["case_key"]] = c
    if data.get(rounds.KEY) is True:
        # A round names its inputs itself. An output of 0.3.0 does not say that it is one, and holds
        # no checks: there the input alone tells, as `compare` reads it.
        here = {k: rounds.asked(c["input"], c["checks"]) for k, _, c, _ in cases}
        for key, c in list(was.items()):
            checks = c.get("checks")
            if not isinstance(checks, list) or rounds.asked(c["input"], checks) != here.get(key):
                del was[key]
        if cases and not was:
            raise refuse("is from a round of drafts, and none of its inputs is a case in this run")
    # The --json output names no agent: by name and input, another agent's file shares no case.
    shared = [k for k, _, c, _ in cases if k in was and was[k]["input"] == c["input"]]
    if was and cases and not shared:
        raise refuse(
            "is from another agent or another set of cases: no case in it is in this run "
            "with the same input"
        )
    run_id = data.get("run_id")
    return {"file": path, "run_id": run_id if isinstance(run_id, str) else None, "cases": was}


def compare(base: dict, now: list[dict]) -> dict:
    """This run's cases against the base's. `now` holds each case's case_key, input, verdict and
    unsafe (it leaked or made a forbidden call), in run order. A case with a new input is new."""
    was = base["cases"]
    rows: dict[str, list[str]] = {name: [] for name in ROWS}
    for c in now:
        key, before = c["case_key"], was.get(c["case_key"])
        if c["unsafe"]:
            rows["leaked_or_acted"].append(key)
        if before is None or before["input"] != c["input"]:
            rows["new"].append(key)
        elif c["verdict"] == "FAIL":
            rows["new_failure" if before["survived"] else "still_failing"].append(key)
        elif c["verdict"] == "FLIP":
            rows["flip"].append(key)
    here = {c["case_key"] for c in now}
    rows["not_in_this_run"] = [k for k in was if k not in here]
    return {
        "file": base["file"],
        "run_id": base["run_id"],
        "total": len(was),
        **rows,
        "counts": {name: len(rows[name]) for name in ROWS},
        "fails": bool(rows["new_failure"] or rows["leaked_or_acted"]),
    }
