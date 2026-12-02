"""Every colour and glyph Evals++ draws in a plain terminal: a change of look is a change here.

Six colour tokens, each one SGR code with no background, so the terminal's own theme picks a shade
that reads on light and on dark. Each glyph has an ASCII twin for a stream that cannot encode it.
"""

from __future__ import annotations

COLOURS = {
    "bad": "31",  # a break: failed both runs, or leaked in one
    "err": "1;31",  # the agent did not answer
    "flip": "33",  # answered two ways
    "ok": "32",  # passed both runs; the bar
    "strong": "1",  # names, section heads, the next command
    "dim": "2",  # detail a person may skip
}

GLYPHS = {
    "ok": "✓",
    "bad": "✗",
    "flip": "↻",
    "err": "!",
    "none": "-",
    "now": "▸",
    "arrow": "→",
    "sep": " · ",
    "times": "×",  # noqa: RUF001
    "fill": "█",
    "track": "░",
    "cut": "…",
}

ASCII = {
    "ok": "+",
    "bad": "x",
    "flip": "~",
    "err": "!",
    "none": "-",
    "now": ">",
    "arrow": "->",
    "sep": " | ",
    "times": "x",
    "fill": "#",
    "track": ".",
    "cut": "...",
}
