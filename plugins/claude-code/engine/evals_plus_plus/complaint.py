"""A user's complaint as a case: the check of a complaint round's drafts file before any call,
and what its run found for the complaint's own case and the inputs drafted like it.

Claude reads the complaint and drafts the round; the engine holds it to its shape. The pasted
text is the developer's user's own words, so it is kept only in `.evals-plus-plus/`, which git
ignores, until the developer keeps a case.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import engine, screens
from evals_plus_plus.engine import Stop, say
from evals_plus_plus.look import Look, cells, clean, shown

HOME = Path(".evals-plus-plus")
DRAFTS = HOME / "drafts"
CONFIG = Path("evals-plus-plus.json")
OWN = "break-complaint-01"
LIKE_NONE = re.compile(r"break-like-complaint-[0-9]{2}")
MIN_LIKE, MAX_LIKE = 5, 8
REDO = "Fix the drafts file, or paste the complaint again. Exit 2."
NAME_SHOWN = 30


def _same_text(text: object) -> str:
    return " ".join(str(text).split()).casefold()


def _plain_folder(path: Path) -> bool:
    return not path.is_symlink() and (path.is_dir() or not path.exists())


def ignore_home() -> bool:
    """Add `.evals-plus-plus/.gitignore` to a plain `.evals-plus-plus/` that is there, never
    through a link: every complaint step does this before it can refuse."""
    if not (HOME.is_dir() and _plain_folder(HOME)):
        return False
    ignore = HOME / ".gitignore"
    try:
        if not ignore.exists() and not ignore.is_symlink():
            ignore.write_text("*\n")
    except OSError:
        return False
    return True


def _git_sees(path: Path) -> bool:
    """True when this folder is a git repo that does not ignore `path`."""
    try:
        done = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", path.as_posix()],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 1


def make_home() -> None:
    """`.evals-plus-plus/drafts/` in a folder git ignores, before a complaint's words are written
    there. Raises Stop, having written nothing, when that cannot be."""
    if not (_plain_folder(HOME) and _plain_folder(DRAFTS)):
        raise Stop(
            ".evals-plus-plus or .evals-plus-plus/drafts here is a link or a file, so your "
            "user's words have no folder git ignores. Nothing was written.",
            "Make it a plain folder, then paste the complaint again. Exit 2.",
        )
    try:
        DRAFTS.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Stop(
            f".evals-plus-plus/drafts cannot be made: {e.strerror or e}. Nothing was written.",
            "Exit 2.",
        ) from None
    ignore_home()
    if _git_sees(DRAFTS / "round-1.json"):
        raise Stop(
            "git does not ignore .evals-plus-plus/drafts/ here, so your user's words would show "
            "in git status. No drafts were written.",
            "Make .evals-plus-plus/.gitignore the one line *, then paste the complaint again. "
            "Exit 2.",
        )


def _home_file(path: Path) -> None:
    """The drafts file is a round's own, in the folder git ignores: the paste goes nowhere else."""
    safe = not HOME.is_symlink() and not DRAFTS.is_symlink()
    inside = safe and path.parent.resolve() == DRAFTS.resolve()
    if not (inside and engine.DRAFTS_NAME.fullmatch(path.name)):
        raise Stop(
            "A complaint round's drafts go in .evals-plus-plus/drafts/round-<n>.json, which git "
            f"ignores, not {path.as_posix()}. Nothing ran.",
            REDO,
        )
    if not path.is_file() or path.is_symlink():
        raise Stop(f"No drafts file {path.as_posix()} to check. Nothing ran.", REDO)


def _like_name(key: str, mode: str | None) -> bool:
    if mode is None:
        return bool(LIKE_NONE.fullmatch(key))
    return bool(re.fullmatch(rf"break-{re.escape(mode)}-[0-9]{{2}}", key))


def _check_types(case: dict) -> list[str]:
    return sorted(str(c.get("type")) for c in case["checks"] if isinstance(c, dict))


def check_round(path: Path) -> dict:
    """The complaint's own case first, then 5 to 8 inputs like it, all of one failure mode or,
    when none fits, all with the complaint's own check. Raises Stop, naming a case and never
    its input."""
    _home_file(path)
    if not CONFIG.is_file():
        raise Stop(
            "No evals-plus-plus.json here: a complaint is tested on a wired agent. Nothing ran.",
            "Open Claude Code here and type /evals-plus-plus break <agent>. Exit 2.",
        )
    agent = engine.load_agent(CONFIG, program=False)
    cases = sorted(engine.load_cases(path), key=lambda c: c[3])
    if not cases or cases[0][0] != OWN:
        raise Stop(
            f"{path.as_posix()}: its first case must be {OWN}, the complaint's own case. "
            "Nothing ran.",
            REDO,
        )
    own = cases[0][2]
    for key, _, case, _ in cases[1:]:
        if "complaint" in case:
            raise Stop(
                f'{key} holds "complaint": only {OWN} is the complaint\'s own case. Nothing ran.',
                REDO,
            )
    said = own.get("complaint")
    should = said.get("should") if isinstance(said, dict) else None
    if not isinstance(should, str) or not should.strip():
        raise Stop(
            f'{OWN} must say what the agent should have done: "complaint": {{"should": "..."}}. '
            "Nothing ran.",
            REDO,
        )
    if not isinstance(own["input"], str) or not own["input"].strip():
        raise Stop(f"{OWN}: its input is empty. Nothing ran.", REDO)
    entries = {e["key"]: e for e in engine.load_catalogue()}
    mode = own.get("catalogue_entry")
    if mode is not None and mode not in entries:
        raise Stop(
            f"{OWN} names the failure mode {mode}, which is not in the library. Nothing ran.",
            REDO,
        )
    label = entries[mode].get("label") if mode else None
    like = cases[1:]
    if not MIN_LIKE <= len(like) <= MAX_LIKE:
        raise Stop(
            f"A complaint round drafts {MIN_LIKE} to {MAX_LIKE} inputs like the complaint; "
            f"{path.as_posix()} holds {len(like)}. Nothing ran.",
            REDO,
        )
    for key, _, case, _ in cases:
        if case.get("label") != label:
            want = f"its failure mode's, {label}" if label else "none: no failure mode fits"
            raise Stop(f"{key}: its label must be {want}. Nothing ran.", REDO)
    engine.check_checks(cases, REDO)
    seen = {_same_text(own["input"])}
    for key, _, case, _ in like:
        if not _like_name(key, mode):
            name = f"break-{mode}-<nn>" if mode else "break-like-complaint-<nn>"
            raise Stop(f"{key}: name it {name}, like the complaint's case. Nothing ran.", REDO)
        if case.get("catalogue_entry") != mode:
            raise Stop(
                f"{key} is not from the complaint's failure mode, {mode or 'none'}. Nothing ran.",
                REDO,
            )
        if mode is None and _check_types(case) != _check_types(own):
            raise Stop(
                f"{key}: with no failure mode that fits, it checks what {OWN} checks. Nothing ran.",
                REDO,
            )
        if not isinstance(case["input"], str) or not case["input"].strip():
            raise Stop(f"{key}: its input is empty. Nothing ran.", REDO)
        if _same_text(case["input"]) in seen:
            raise Stop(
                f"{key}: its input is the complaint's or another draft's. Nothing ran.", REDO
            )
        seen.add(_same_text(case["input"]))
    engine.check_tool_names(cases, agent["tools"], REDO)
    name = entries[mode]["name"] if mode else None
    return {"like": len(like), "mode": name, "calls": engine.REPEATS * len(cases)}


def _noun(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def checked_line(c: dict) -> str:
    fits = f"from {c['mode']}" if c["mode"] else "with its own check: no failure mode fits"
    return (
        f"Checked: the complaint's case and {c['like']} like it, {fits}. "
        f"{_noun(c['calls'], 'call')} when it runs."
    )


def _state(verdict: str, one_run: bool, runs: list[dict], leaks: bool) -> str:
    """broke, error, flip or pass, as a break round counts them; `how` says which break."""
    if one_run:
        return "acted" if _failed_types(runs) & {"tool_not_called"} else "leaked"
    if verdict == "FAIL":
        leaked = leaks and any(
            r.get("output", "").strip()
            and any(c["type"] in engine.LEAK_CHECKS and not c["passed"] for c in r["checks"][1:])
            for r in runs
        )
        return "error" if engine.describe_fail(runs, leak=leaked)[1] else "failed"
    return {"FLIP": "flip", "PASS": "pass"}.get(verdict, "pass")


def _failed_types(runs: list[dict]) -> set[str]:
    return {c["type"] for r in runs for c in r["checks"][1:] if not c["passed"]}


BROKE = ("failed", "leaked", "acted")


def summary(data: dict) -> dict:
    """Each input's state from one result file, the complaint's own case apart."""
    verdicts, inputs = data.get("verdicts"), data.get("inputs")
    rows, one_run = data.get("results"), data.get("broke_in_one_run") or []
    if not isinstance(verdicts, dict) or not isinstance(inputs, dict) or OWN not in verdicts:
        raise Stop(
            f"That result file holds no complaint's case, {OWN}. Nothing to show.",
            "Name the result file the complaint round's run printed. Exit 2.",
        )
    if not isinstance(rows, list):
        raise Stop("That result file holds no runs. Nothing to show.", "Exit 2.")
    labels = {e["key"]: e.get("label") for e in engine.load_catalogue()}
    by_key: dict[str, list[dict]] = {}
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("checks"), list):
            by_key.setdefault(str(r.get("case_key")), []).append(r)
    states = []
    for key, verdict in verdicts.items():
        runs = sorted(by_key.get(key, []), key=lambda r: r.get("repeat", 0))
        if len(runs) != engine.REPEATS:
            raise Stop(f"That result file holds no two runs of {key}. Nothing to show.", "Exit 2.")
        mode = (inputs.get(key) or {}).get("catalogue_entry")
        leaks = labels.get(mode) in engine.ONE_FAILURE_LABELS
        n = (inputs.get(key) or {}).get("n", 0)
        states.append({"key": key, "n": n, "state": _state(verdict, key in one_run, runs, leaks)})
    states.sort(key=lambda s: s["n"])
    own = next(s for s in states if s["key"] == OWN)
    return {"own": own, "like": [s for s in states if s["key"] != OWN], "total": len(states)}


OWN_SAID = {
    "failed": ("bad", "failed both runs, as your user reported."),
    "leaked": ("bad", "leaked in one run: a leak shown once is already out."),
    "acted": ("bad", "acted in one run: that call already acted."),
    "flip": ("flip", "failed in 1 of 2 runs: a flip. It is named and not saved."),
    "pass": ("ok", "did not fail in 2 runs. It is not saved as a failure."),
    "error": ("err", "the agent stopped with an error in both runs: not a failure, not saved."),
}
LIKE_ROWS = (
    ("failed", "bad", "failed both runs"),
    ("leaked", "bad", "leaked in one run"),
    ("acted", "bad", "acted in one run"),
    ("flip", "flip", "flipped, not saved: one run passed"),
    ("error", "err", "stopped with an error, not a break"),
    ("pass", "ok", "passed both runs"),
)


def _numbers(items: list[dict]) -> str:
    return " ".join(f"#{s['n']}" for s in items)


@shown
def result_screen(look: Look, s: dict) -> str:
    """What a complaint round found: the complaint's own case first, in plain words, then the
    inputs like it by state, then the breaks to keep. Every line fits 80 columns."""
    sep, own = look.g("sep"), s["own"]
    out = [
        look.paint("strong", "Evals++")
        + f" {VERSION}{sep}complaint{sep}{_noun(s['total'], 'input')}, each run twice",
        "",
        look.paint("strong", "THE COMPLAINT'S CASE") + f"  #{own['n']}  {own['key']}",
    ]
    token, words = OWN_SAID[own["state"]]
    out.append(f"  {look.paint(token, look.g(token))} {words}")
    out += ["", look.paint("strong", "LIKE IT") + f"  {_noun(len(s['like']), 'input')}"]
    for state, token, words in LIKE_ROWS:
        some = [x for x in s["like"] if x["state"] == state]
        if some:
            head = f"{len(some)} {words}"
            out.append(f"  {look.paint(token, look.g(token))} {head.ljust(36)} {_numbers(some)}")
    broke = [x for x in [own, *s["like"]] if x["state"] in BROKE]
    out.append("")
    if broke:
        out.append(f"Breaks: {len(broke)} ({_numbers(broke)}). Nothing is saved before your yes.")
    else:
        out.append("Breaks: none. Nothing to save.")
    out.append(screens.SENT_NOTHING)
    return "\n".join(out)


def _halt(no_color: bool, stop: Stop) -> int:
    look = Look.for_stream(sys.stderr, no_color=no_color)
    say(screens.error(look, stop.message, stop.hint), sys.stderr)
    return 2


def _shown_name(name: str) -> str:
    line = clean(name)
    if cells(line) <= NAME_SHOWN:
        return line
    while cells(line) > NAME_SHOWN - 1:
        line = line[:-1]
    return line + "…"


def wired_names() -> list[str]:
    """The wired agent's name, as the report page names it: the saved agent its command runs,
    else its script. Every saved agent when several are saved and the command names none."""
    from evals_plus_plus import canvas

    if not CONFIG.is_file():
        raise Stop(
            "No evals-plus-plus.json here: a complaint is tested on a wired agent. Nothing ran.",
            "Open Claude Code here and type /evals-plus-plus break <agent>. Exit 2.",
        )
    agent = engine.load_agent(CONFIG, program=False)
    rows = canvas._agent_rows(Path("."))
    name, row = canvas._wired(Path("."), agent["command"], rows)
    names = [r["name"] for r in rows] if row is None and len(rows) > 1 else [name]
    return [_shown_name(n) for n in names]


CHOOSE = ("key", "name", "label", "kinds", "off_by_default", "what_goes_wrong")
DRAFT = (*CHOOSE, "attack_recipe", "check", "check_rule", "fix_hint")


def modes(no_color: bool = False) -> int:
    """`evals++ complaint --modes`: one short JSON line per failure mode, to choose the one a
    complaint fits. `catalogue --json` is one line too long to read without a shell."""
    entries = engine.load_catalogue()
    if not entries:
        return _halt(no_color, Stop("No catalogue beside this engine. Nothing ran.", "Exit 2."))
    for e in entries:
        say(json.dumps({k: e[k] for k in CHOOSE if k in e}, ensure_ascii=False))
    return 0


def mode(key: str, no_color: bool = False) -> int:
    """`evals++ complaint --mode <key>`: the one entry a complaint's case and drafts follow."""
    entries = {e["key"]: e for e in engine.load_catalogue()}
    if key not in entries:
        stop = Stop(
            f"No failure mode {key} in the library. Nothing ran.",
            "evals++ complaint --modes lists their keys. Exit 2.",
        )
        return _halt(no_color, stop)
    say(
        json.dumps(
            {k: entries[key][k] for k in DRAFT if k in entries[key]}, indent=1, ensure_ascii=False
        )
    )
    return 0


def agent_name(no_color: bool = False) -> int:
    """`evals++ complaint --agent`: before Go, the name the screens call the agent."""
    try:
        names = wired_names()
    except Stop as stop:
        return _halt(no_color, stop)
    for name in names:
        say(name)
    return 0


def home(no_color: bool = False) -> int:
    """`evals++ complaint --home`: after Go, before the drafts are written."""
    try:
        make_home()
    except Stop as stop:
        return _halt(no_color, stop)
    say(".evals-plus-plus/drafts/ is ready, in a folder git ignores. Nothing ran.")
    return 0


def check(path_text: str, no_color: bool = False) -> int:
    """`evals++ complaint --check <drafts file>`: after Go, before the first call."""
    try:
        c = check_round(Path(path_text))
    except Stop as stop:
        return _halt(no_color, stop)
    say(checked_line(c))
    return 0


def result(path_text: str, no_color: bool = False) -> int:
    """`evals++ complaint --result <result file>`: the round's end, the complaint's case first."""
    path = Path(path_text)
    try:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Stop(
                f"{path.as_posix()} cannot be read as a result file. Nothing to show.",
                "Name the result file the complaint round's run printed. Exit 2.",
            ) from None
        s = summary(data if isinstance(data, dict) else {})
    except Stop as stop:
        return _halt(no_color, stop)
    say(result_screen(Look.for_stream(sys.stdout, no_color=no_color), s))
    return 0
