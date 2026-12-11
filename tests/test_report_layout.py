"""The report page in a real browser: nothing spills, scrolls sideways or breaks mid-word."""

import pytest

from canvas_fixtures import FIXTURES, LONG_NAMES, wide
from evals_plus_plus.report import html_report
from page_layout import as_printed, chrome, measure

CHROME = chrome()
pytestmark = pytest.mark.skipif(
    CHROME is None,
    reason=(
        "no local Chrome or Chromium to measure the page in; EVALS_PLUS_PLUS_CHROME can name one"
    ),
)

# `wide` is past 200 KB in full, so it draws unwired agents as rows and one case name per step.
PAGES = {**FIXTURES, "long_names": LONG_NAMES, "wide": wide(100, 30)}
WIDTHS = (1440, 1280, 1024, 800)
PAPER = 720
SCREEN = [f"{k}@{w}" for k in PAGES for w in WIDTHS]
PRINTED = [f"{k}@print" for k in PAGES]

# The long-names page with rules that clip its steps table: the measurement has to see what
# they do, or a pass below means nothing.
CLIPPING = "<style>td code{white-space:nowrap}.steps{table-layout:auto}</style></head>"


@pytest.fixture(scope="module")
def found():
    todo = {f"{k}@{w}": (html_report(c), w) for k, c in PAGES.items() for w in WIDTHS}
    todo.update({f"{k}@print": (as_printed(html_report(c)), PAPER) for k, c in PAGES.items()})
    todo["control@1024"] = (html_report(LONG_NAMES).replace("</head>", CLIPPING, 1), 1024)
    return measure(todo, CHROME)


def test_the_measurement_sees_a_clipped_table(found):
    assert found["control@1024"]["scroll"] or found["control@1024"]["spill"]


@pytest.mark.parametrize("key", SCREEN + PRINTED)
def test_each_frame_is_as_wide_as_asked(found, key):
    want = PAPER if key.endswith("@print") else int(key.split("@")[1])
    assert found[key]["width"] == want


@pytest.mark.parametrize("key", SCREEN + PRINTED)
def test_nothing_spills_out_of_its_cell_or_scrolls_sideways(found, key):
    assert found[key]["spill"] == [] and found[key]["scroll"] == []


@pytest.mark.parametrize("key", SCREEN + PRINTED)
def test_names_and_commands_wrap_between_words(found, key):
    assert found[key]["broken"] == []


@pytest.mark.parametrize("key", SCREEN + PRINTED)
def test_side_lines_are_no_larger_than_their_cell_text(found, key):
    assert found[key]["sizes"] == []
