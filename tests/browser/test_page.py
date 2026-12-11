"""The public page in a real browser: it loads, fits a phone, and meets WCAG AA (#280, D-098).

The page reads the pipeline's own public files (`tests.browser.payloads`, the widest case)
from the same local origin, with its CSP in force. Each width's screenshot and axe report are
kept under `data/reports/browser/`, which CI uploads.
"""

import re

import pytest

from airwatch.monitoring import drift
from tests.browser import payloads
from tests.browser.page import (
    DESKTOP_WIDTH,
    PHONE_WIDTHS,
    SITE,
    WIDTHS,
    Opener,
    box_widths,
    keep,
    overflow,
    scan,
    violations,
)

pytestmark = pytest.mark.browser

APP = (SITE / "app.js").read_text(encoding="utf-8")
RULES_THAT_MUST_RUN = {"color-contrast", "document-title", "html-has-lang", "list"}
TABLE_BOXES = {"monitors-heading", "history-heading", "drift-heading"}


def _constant(name: str) -> str:
    """One of app.js's exported constants, as written, so the test and the page agree."""
    found = re.search(rf'^export const {name} = "?([^";]+)"?;$', APP, re.M)
    assert found is not None, name
    return found.group(1)


SHOWN_DAYS = int(_constant("HISTORY_DAYS"))
DRIFT_UNAVAILABLE = _constant("DRIFT_UNAVAILABLE")


@pytest.mark.parametrize("width", WIDTHS)
def test_the_page_shows_every_file_from_its_own_origin_with_no_error(
    open_at: Opener, width: int
) -> None:
    opened = open_at(width)
    page = opened.page
    keep(f"page-{width}", page)
    assert opened.problems == []
    assert opened.outside == []
    assert page.locator("#status").is_hidden()
    assert page.locator("#monitors tr").count() == len(payloads.FORECASTS)
    assert page.locator("#no-forecast li").count() == 1
    assert page.locator("#history tr").count() == SHOWN_DAYS < payloads.HISTORY_DAYS
    assert page.locator("#drift-columns tr").count() == len(drift.DRIFT_COLUMNS)
    assert page.locator("#drift-verdict").text_content() != DRIFT_UNAVAILABLE


@pytest.mark.parametrize("width", PHONE_WIDTHS)
def test_the_page_never_scrolls_sideways_on_a_phone(open_at: Opener, width: int) -> None:
    scroll_width, client_width = overflow(open_at(width).page)
    assert client_width == width
    assert scroll_width <= client_width


def test_every_table_fits_its_box_at_desktop_width(open_at: Opener) -> None:
    """On a phone a wide table scrolls inside its box (D-036); on a desktop none does (D-099)."""
    widths = box_widths(open_at(DESKTOP_WIDTH).page)
    assert set(widths) == TABLE_BOXES
    overflowing = {name: w for name, w in widths.items() if w[0] > w[1]}
    assert overflowing == {}, f"(scroll width, client width) by box: {overflowing}"


@pytest.mark.parametrize("width", WIDTHS)
def test_axe_finds_no_wcag_aa_violation(open_at: Opener, width: int) -> None:
    page = open_at(width).page
    report = scan(page)
    keep(f"axe-{width}", page, report)
    ran = {r["id"] for r in report["passes"]} | {r["id"] for r in report["incomplete"]}
    assert ran >= RULES_THAT_MUST_RUN, "axe skipped rules it must run: the scan did too little"
    assert violations(report) == []
