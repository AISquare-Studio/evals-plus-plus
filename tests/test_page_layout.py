"""The page the browser tests open names its encoding, so Chrome never guesses it. No Chrome
needed: a stand-in reads the file each test would have Chrome open."""

from __future__ import annotations

import subprocess

import pytest

import page_layout
import test_pages_layout

MARKS = "<p>▲ worse · ▼ better, é</p>"


@pytest.fixture
def opened(monkeypatch):
    """The bytes of each page Chrome was asked to open."""
    seen = []

    def stand_in(command, **_):
        with open(command[-1][len("file://") :], "rb") as f:
            seen.append(f.read())
        return subprocess.CompletedProcess(command, 0, '<pre id="found">{}</pre>', "")

    monkeypatch.setattr(subprocess, "run", stand_in)
    return seen


@pytest.mark.parametrize("which", ["measure", "probe"])
def test_the_host_page_names_utf_8_first_and_is_written_as_it(opened, monkeypatch, which):
    pages = {"a": (MARKS, 390)}
    if which == "measure":
        page_layout.measure(pages, "a-browser")
    else:
        monkeypatch.setattr(test_pages_layout, "CHROME", "a-browser")
        test_pages_layout.probe(pages)
    (page,) = opened
    # A browser looks for the encoding in the first 1024 bytes only.
    head = page[:1024]
    assert b'<head><meta charset="utf-8">' in head
    assert head[: head.index(b"<meta")].isascii()
    assert "▲ worse · ▼ better, é".encode() in page
