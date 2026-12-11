"""The browser check still catches what it is for (#280, D-098).

Each mistake is planted in the loaded page's DOM while the test runs; `site/` never changes. A
check that stopped working (axe not loaded, the wrong element measured, a request let through)
would pass every page, so each plant must be caught, and by the rule meant to catch it.
"""

import pytest

from airwatch.forecast.publish import LATEST_KEY
from tests.browser.page import DESKTOP_WIDTH, Opener, box_widths, overflow, scan

pytestmark = pytest.mark.browser

PHONE = 360
PLANT = """(html) => {
  const box = document.createElement("div");
  box.id = "planted";
  document.querySelector("main").append(box);
  box.innerHTML = html;
}"""


def test_a_planted_wide_element_scrolls_the_page_sideways(open_at: Opener) -> None:
    page = open_at(PHONE).page
    assert overflow(page) == (PHONE, PHONE)
    page.evaluate(
        """() => {
          const wide = document.createElement("div");
          wide.style.width = "400px";
          wide.style.height = "1px";
          document.querySelector("main").append(wide);
        }"""
    )
    scroll_width, client_width = overflow(page)
    assert client_width == PHONE
    assert scroll_width > client_width


def test_a_planted_wide_cell_overflows_its_table_box_at_desktop_width(open_at: Opener) -> None:
    page = open_at(DESKTOP_WIDTH).page
    before = box_widths(page)
    page.evaluate(
        """() => {
          const cell = document.createElement("td");
          cell.textContent = "planted ".repeat(40);
          cell.style.whiteSpace = "nowrap";
          document.querySelector("#monitors tr").append(cell);
        }"""
    )
    after = box_widths(page)
    scroll_width, client_width = after.pop("monitors-heading")
    assert scroll_width > client_width
    assert client_width == before.pop("monitors-heading")[1]
    assert after == before


@pytest.mark.parametrize(
    ("html", "rule"),
    [
        ("<img>", "image-alt"),
        ('<svg role="img" width="20" height="20"><circle r="9"/></svg>', "svg-img-alt"),
        ("<p>planted text</p>", "color-contrast"),
    ],
    ids=["image-without-alt", "svg-without-name", "low-contrast-text"],
)
def test_a_planted_accessibility_mistake_is_named_by_its_rule(
    open_at: Opener, html: str, rule: str
) -> None:
    page = open_at(PHONE).page
    page.evaluate(PLANT, html)
    page.evaluate(
        """() => {
          const p = document.querySelector("#planted p");
          if (p) { p.style.color = "#999999"; p.style.backgroundColor = "#ffffff"; }
        }"""
    )
    found = {v["id"]: [n["target"] for n in v["nodes"]] for v in scan(page)["violations"]}
    assert rule in found, sorted(found)
    planted = [
        page.locator(target[0]).evaluate("(e) => e.closest('#planted') !== null")
        for target in found[rule]
    ]
    assert planted.count(True) == 1, found[rule]


def test_a_request_to_another_origin_is_aborted_and_recorded(open_at: Opener) -> None:
    opened = open_at(PHONE)
    bucket = opened.page.evaluate("async () => (await import('./app.js')).DATA_BASE")
    url = f"{bucket}{LATEST_KEY}"
    reached = opened.page.evaluate(
        "async (url) => { try { await fetch(url); return true; } catch { return false; } }", url
    )
    assert reached is False
    assert opened.outside == [url]


def test_a_console_error_is_recorded(open_at: Opener) -> None:
    opened = open_at(PHONE)
    opened.page.evaluate("() => console.error('planted')")
    assert opened.problems == ["console error: planted"]
