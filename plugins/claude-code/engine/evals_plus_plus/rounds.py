"""Which results count for the saved cases. A round of drafts names its inputs itself, so a draft
can have the name of a saved case and be another one: a round is no run of the saved cases.

A result file says in `drafts` whether a drafts file gave it its cases. A row of a round counts for
the saved case of its name when it is that case as it is saved now: the same input and the same
checks. So a break counts as soon as it is saved, with no new run, and a round of which nothing is
saved changes no figure. Every reader of the saved cases' results reads a file through `count`.
"""

from __future__ import annotations

import hashlib
import json

KEY = "drafts"


def hashed(loaded: list[tuple[str, bytes, dict, int]]) -> dict[str, tuple]:
    """Each case of `engine.load_cases` by its name: the two hashes a result may name it by (of its
    file, as a run of the saved cases does, and of its JSON, as a round does), the case, and its
    number."""
    out = {}
    for key, raw, case, number in loaded:
        texts = (raw, json.dumps(case, sort_keys=True).encode())
        out[key] = (tuple(hashlib.sha256(text).hexdigest() for text in texts), case, number)
    return out


def asked(case_input: object, checks: list) -> str:
    """What a case asks: its input and, of each check, the type and the value, which is all the
    engine reads of one. A title, an owner or a fix line is no part of it."""
    read = [[c.get("type"), c.get("value")] if isinstance(c, dict) else [c] for c in checks]
    return json.dumps([case_input, read], sort_keys=True)


def _is(row: dict, inputs: dict, hashes: tuple, case: dict) -> bool:
    if row.get("case_sha256") in hashes:
        return True
    # Saving adds a title and a fix line, and with them another hash. The file holds what was asked:
    # each check in the row, after the engine's own `agent_ran`, and the input in `inputs`. Files of
    # 0.3.0 hold both too. A round that was stopped has no `inputs`, and no break is saved from one.
    kept, checks = inputs.get(row["case_key"]), row.get("checks")
    if not isinstance(kept, dict) or "input" not in kept or not isinstance(checks, list):
        return False
    return asked(kept["input"], checks[1:]) == asked(case["input"], case["checks"])


def _is_round(rows: list[dict], saved: dict) -> bool:
    """Whether a file that does not say it, one of 0.3.0, is a round's. A run of the saved cases
    names each by the hash of its file, which no round does: one such row shows a run of them."""
    named = {key: hashes[0] for key, (hashes, _, _) in saved.items()}
    return not any(r.get("case_sha256") == named.get(r["case_key"], "") for r in rows)


def count(data: dict, saved: dict[str, tuple]) -> dict:
    """A result file's data with the rows that count for a saved case, `hashed`'s, and in `drafts`
    whether a round made it. A run of the saved cases that says so is given back as it is: there a
    name is the case's own, also once that case is edited. In a round, and in a file that does not
    say, only a row that is the case saved now counts, and it is named by that case's file."""
    if data.get(KEY) is False:
        return data
    rows = [
        r for r in data["results"] if isinstance(r, dict) and isinstance(r.get("case_key"), str)
    ]
    held = data.get("inputs")
    held = held if isinstance(held, dict) else {}
    own = {r["case_key"] for r in rows} & saved.keys()
    for r in rows:
        if r["case_key"] in own and not _is(r, held, *saved[r["case_key"]][:2]):
            own.remove(r["case_key"])
    out = dict(data)
    out[KEY] = data[KEY] if data.get(KEY) is True else _is_round(rows, saved)
    out["results"] = [
        dict(r, case_sha256=saved[r["case_key"]][0][0]) for r in rows if r["case_key"] in own
    ]
    for name in ("verdicts", "inputs"):
        if isinstance(data.get(name), dict):
            out[name] = {key: said for key, said in data[name].items() if key in own}
    if isinstance(data.get("broke_in_one_run"), list):
        out["broke_in_one_run"] = [key for key in data["broke_in_one_run"] if key in own]
    if rows and rows[-1]["case_key"] not in own:
        out.pop("stopped", None)  # It says the last row's case broke, and that one is not here.
    return out


def of_round(data: dict) -> bool:
    """Whether a round made this file, once `count` has read it."""
    return data.get(KEY) is True


def whole(runs: list, of_round=of_round) -> list[list]:
    """The runs, newest first, as pictures of all the saved cases: each run of them with the rounds
    after it, up to the next run, since a round says more of the cases it ran and nothing of the
    rest. Rounds older than every run of them are one picture together. Newest first in each."""
    out: list[list] = []
    after: list = []
    for run in runs:
        after.append(run)
        if not of_round(run):
            out.append(after)
            after = []
    return [*out, after] if after else out


def named_by(picture: list, of_round=of_round):
    """The run a picture goes by: the run of the saved cases in it, else its newest round."""
    return picture[0] if of_round(picture[-1]) else picture[-1]
