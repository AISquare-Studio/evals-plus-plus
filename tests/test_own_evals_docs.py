"""The docs' sample of coverage from a repo's own evals is what the command prints."""

from __future__ import annotations

from pathlib import Path

import pytest

from test_coverage import OWN_SCREEN

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["README.md", "QUICKSTART.md"])
def test_the_sample_in_the_docs_is_the_real_screen(name):
    assert OWN_SCREEN in (ROOT / name).read_text(encoding="utf-8")
