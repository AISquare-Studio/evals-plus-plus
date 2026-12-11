"""Section 4's decisions: colour, glyphs, the live line, width; and agent text as data."""

import io

import pytest

from evals_plus_plus import theme
from evals_plus_plus.look import (
    Look,
    ascii_only,
    cells,
    clean,
    colour_on,
    progress_on,
    shown,
)


class Stream(io.StringIO):
    def __init__(self, tty: bool, encoding: str = "utf-8"):
        super().__init__()
        self._tty, self._encoding = tty, encoding

    def isatty(self):
        return self._tty

    @property
    def encoding(self):
        return self._encoding


TTY, PIPE = Stream(True), Stream(False)


@pytest.mark.parametrize(
    ("stream", "env", "flags", "want"),
    [
        (TTY, {}, {}, True),
        (PIPE, {}, {}, False),
        (TTY, {}, {"as_json": True}, False),
        (TTY, {}, {"no_color": True}, False),
        (TTY, {"NO_COLOR": "1"}, {}, False),
        (TTY, {"NO_COLOR": ""}, {}, True),
        (PIPE, {"FORCE_COLOR": "1"}, {}, True),
        (PIPE, {"FORCE_COLOR": "0"}, {}, False),
        (PIPE, {"FORCE_COLOR": ""}, {}, False),
        (PIPE, {"FORCE_COLOR": "1", "NO_COLOR": "1"}, {}, False),
        (PIPE, {"FORCE_COLOR": "1"}, {"as_json": True}, False),
        (TTY, {"TERM": "dumb"}, {}, False),
        (PIPE, {"TERM": "dumb", "FORCE_COLOR": "1"}, {}, True),
    ],
)
def test_colour_is_decided_in_the_specs_order(stream, env, flags, want):
    assert colour_on(stream, env, **flags) is want


@pytest.mark.parametrize(
    ("encoding", "env", "want"),
    [
        ("utf-8", {}, False),
        ("UTF-8", {}, False),
        ("utf8", {}, False),
        ("latin-1", {}, True),
        ("ascii", {}, True),
        ("utf-8", {"EVALS_PLUS_PLUS_ASCII": "1"}, True),
        ("no-such-codec", {}, True),
    ],
)
def test_glyphs_only_on_a_utf8_stream(encoding, env, want):
    assert ascii_only(Stream(False, encoding), env) is want


@pytest.mark.parametrize(
    ("stream", "env", "as_json", "want"),
    [
        (TTY, {}, False, True),
        (PIPE, {}, False, False),
        (TTY, {}, True, False),
        (TTY, {"CI": "true"}, False, False),
        (TTY, {"CI": "1"}, False, False),
        (TTY, {"CI": "false"}, False, True),
        (TTY, {"TERM": "dumb"}, False, False),
    ],
)
def test_the_live_line_only_on_a_terminal_outside_ci(stream, env, as_json, want):
    assert progress_on(stream, env, as_json) is want


def test_a_terminal_fits_to_its_width_and_a_pipe_never_cuts():
    on_tty = Look.for_stream(Stream(True), env={"COLUMNS": "80"})
    assert (on_tty.fit, on_tty.width, on_tty.colour) == (True, 80, True)
    piped = Look.for_stream(Stream(False), env={"COLUMNS": "80"})
    assert (piped.fit, piped.colour) == (False, False)
    assert piped.cut("x" * 500, 10) == "x" * 500
    assert piped.wrap("a " * 300, 10) == ["a " * 300]


def test_json_never_fits_or_colours_even_on_a_terminal():
    lk = Look.for_stream(Stream(True), as_json=True, env={"FORCE_COLOR": "1"})
    assert (lk.fit, lk.colour) == (False, False)


def test_a_narrow_terminal_is_read_as_40_columns():
    assert Look.for_stream(Stream(True), env={"COLUMNS": "12"}).width == 40


def test_agent_text_is_data_every_control_character_prints_as_a_space():
    raw = "ok\x1b[31mred\x07\x00\x7f\x9b2J\r\nend\t"
    out = clean(raw)
    assert "\x1b" not in out and "\x07" not in out and "\x9b" not in out
    assert all(ord(ch) >= 32 and ord(ch) != 0x7F for ch in out)
    assert len(out) == len(raw)


def test_cells_counts_wide_characters_twice_and_combining_marks_not_at_all():
    assert cells("abc") == 3
    assert cells("日本語") == 6
    assert cells("한국어") == 6
    assert cells("é") == 1
    assert cells(theme.GLYPHS["ok"] + theme.GLYPHS["fill"] + theme.GLYPHS["arrow"]) == 3


def test_cut_and_wrap_never_pass_the_room_with_wide_text():
    lk = Look(fit=True, width=80)
    text = "日本語のテキスト" * 10
    for room in range(5, 40):
        assert cells(lk.cut(text, room)) <= room
    for line in lk.wrap("営業時間 は 10:00 から です " * 20, 30):
        assert cells(line) <= 30


def test_wrap_never_splits_a_path():
    lk = Look(fit=True, width=40)
    path = ".evals-plus-plus/drafts/round-1-with-a-very-long-name.json"
    lines = lk.wrap(f"The file {path} is not valid JSON.", 30)
    assert path in lines


def test_shown_cleans_a_dicts_keys_as_well_as_its_values():
    @shown
    def echo(value):
        return value

    given = {"bad\x1b[31mtool": {"ok\x07": ["a\x1b"]}, 2: "b\x7f"}
    assert echo(given) == {"bad [31mtool": {"ok ": ["a "]}, 2: "b "}
