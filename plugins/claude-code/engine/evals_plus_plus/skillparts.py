"""The code that sits in a JSON file: a notebook's cells, package.json's scripts, and hooks.

Each comes out as a text of its own, read like a script. It keeps the line of the file each of its
lines stands on, so a sign names the place in the file a person would open.
"""

from __future__ import annotations

import json
import re
import shlex

from evals_plus_plus.skillshell import SHELLS
from evals_plus_plus.skilltext import Clock, Doc

NOTEBOOK = ".ipynb"
PACKAGE = "package.json"
# Keys of a settings file under which every `command` is run with no word from the agent.
_HOOKS = ("hooks", "mcpServers")
# After so many texts that are not where they should be, their lines are not looked for.
MOST_LOST = 20

_CELL_SHELL = re.compile(r"%%(?:!|script\b|" + "|".join(sorted(SHELLS)) + r")")
_INSTALLS = ("%pip", "%conda", "%mamba", "%uv")


class _Lines:
    """Where each text of a JSON file stands in it. The texts are asked for in the file's order,
    so all of them together take one pass."""

    def __init__(self, doc: Doc):
        self.doc, self.at, self.lost = doc, 0, 0

    def of(self, text: str) -> int:
        for plain in (False, True) if self.lost < MOST_LOST else ():
            shown = json.dumps(text, ensure_ascii=plain)
            at = self.doc.raw.find(shown, self.at)
            if at >= 0:
                self.at = at + len(shown)
                return self.doc.raw_line(at)
        self.lost += 1
        return self.doc.raw_line(self.at)


class _Part:
    """One text in the making: its lines, and the line of the file each stands on."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.numbers: list[int] = []

    def add(self, text: str, n: int) -> None:
        for line in text.split("\n"):
            self.lines.append(line)
            self.numbers.append(n)

    def doc(self, whole: Doc, kind: str, clock: Clock) -> Doc:
        return Doc(whole.rel, "\n".join(self.lines), clock, kind, self.numbers)


def parts(doc: Doc, clock: Clock) -> list[Doc]:
    """The texts to read by themselves in a JSON file; none in any other, or in broken JSON."""
    if doc.suffix not in (".json", NOTEBOOK):
        return []
    try:
        data = json.loads(doc.raw)
    except (ValueError, RecursionError):
        return []
    clock.check()
    lines = _Lines(doc)
    if not isinstance(data, dict):
        return []
    if doc.suffix == NOTEBOOK:
        return _cells(doc, data, lines, clock)
    held = _Part()
    if doc.name == PACKAGE:
        scripts = data.get("scripts")
        for text in scripts.values() if isinstance(scripts, dict) else ():
            clock.check()
            if isinstance(text, str):
                held.add(text, lines.of(text))
    else:
        for command, rest in _commands([data[k] for k in _HOOKS if k in data], clock):
            held.add(" ".join([command, *rest]), lines.of(command))
    return [held.doc(doc, ".sh", clock)] if held.lines else []


def _commands(under: list, clock: Clock):
    """Each `command` under some values, with its `args`, in the order of the file."""
    stack = list(reversed(under))
    while stack:
        clock.check()
        value = stack.pop()
        if isinstance(value, dict):
            command, args = value.get("command"), value.get("args")
            if isinstance(command, list):
                command, args = command[0] if command else None, command[1:]
            if isinstance(command, str):
                args = args if isinstance(args, list) else []
                yield command, [shlex.quote(x) for x in args if isinstance(x, str)]
            stack += reversed([v for k, v in value.items() if k not in ("command", "args")])
        elif isinstance(value, list):
            stack += reversed(value)


def _cells(doc: Doc, data: dict, lines: _Lines, clock: Clock) -> list[Doc]:
    """A notebook's Python, its shell lines and its text. The first is one text over all cells,
    since a cell uses what an earlier one made."""
    code, shell, prose = _Part(), _Part(), _Part()
    cells = data.get("cells")
    if not isinstance(cells, list):
        sheets = data.get("worksheets")
        sheets = sheets if isinstance(sheets, list) else []
        cells = [c for x in sheets if isinstance(x, dict) for c in x.get("cells") or ()]
    for cell in cells:
        clock.check()
        if not isinstance(cell, dict):
            continue
        source = cell.get("source", cell.get("input"))
        held = [x for x in source if isinstance(x, str)] if isinstance(source, list) else [source]
        rows = [
            (line, n)
            for text in held
            if isinstance(text, str)
            for n in (lines.of(text),)
            for line in text.rstrip("\n").split("\n")
        ]
        if cell.get("cell_type") != "code":
            for line, n in [*rows, ("", rows[-1][1])] if rows else ():
                prose.add(line, n)
            continue
        all_shell = bool(rows) and bool(_CELL_SHELL.match(rows[0][0]))
        carried = False
        for line, n in rows[1:] if all_shell else rows:
            said = line.lstrip()
            before, mark, given = line.partition("=")
            if all_shell or carried:
                said = line
            elif said[:1] == "!":
                said = said[1:].lstrip("!")
            elif mark and given.lstrip()[:1] == "!" and "!" not in before:
                # `files = !ls`
                said = given.lstrip()[1:]
            elif said.startswith(_INSTALLS):
                said = said[1:]
            else:
                code.add("" if said[:1] == "%" else line, n)
                continue
            carried = not all_shell and said.rstrip().endswith("\\")
            shell.add(said, n)
    kinds = ((code, ".py"), (shell, ".sh"), (prose, ".md"))
    return [part.doc(doc, kind, clock) for part, kind in kinds if part.lines]
