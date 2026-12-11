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


MAP_MARKS = """() => [...document.querySelectorAll("#map svg .mark")].map((g) => {
  const r = g.querySelector("circle").getBoundingClientRect();
  return {
    panel: g.closest("svg").id,
    site: g.dataset.site,
    rank: g.querySelector("text")?.textContent ?? null,
    title: g.querySelector("title").textContent,
    box: [r.left, r.top, r.right, r.bottom],
  };
})"""
TABLE_ROWS = """() => [...document.querySelectorAll("#monitors tr")].map((tr) =>
  [...tr.querySelectorAll("td")].slice(0, 2).map((td) => td.textContent))"""
MARK_GAP_PX = 2


@pytest.mark.parametrize("width", WIDTHS)
def test_the_maps_numbers_name_the_tables_rows(open_at: Opener, width: int) -> None:
    """Each dot's number is its row's in the monitor table (D-097, D-101), the highest first;
    a monitor with no forecast is a ring with no number; Pinal's two are in the inset."""
    page = open_at(width).page
    assert page.locator("#map").is_visible()
    marks = page.evaluate(MAP_MARKS)
    rows = page.evaluate(TABLE_ROWS)
    assert [rank for rank, _ in rows] == [str(i) for i in range(1, len(payloads.FORECASTS) + 1)]
    named = {m["rank"]: m["title"] for m in marks if m["rank"] is not None}
    assert set(named) == {rank for rank, _ in rows}
    for rank, name in rows:
        assert named[rank].startswith(f"{rank}. {name}:"), (rank, named[rank])
    rings = [m for m in marks if m["rank"] is None]
    assert [m["site"] for m in rings] == [payloads.NO_FORECAST]
    assert rings[0]["title"].endswith("no forecast today")
    assert len(marks) == len(payloads.SITES)
    inset = {m["site"] for m in marks if m["panel"] == "map-inset"}
    assert inset == {s for s in payloads.SITES if s[2:5] == "021"} != set()


@pytest.mark.parametrize("width", WIDTHS)
def test_no_two_map_marks_touch(open_at: Opener, width: int) -> None:
    """At every width, each dot stands apart from the rest by at least 2 px (D-101)."""
    marks = open_at(width).page.evaluate(MAP_MARKS)
    assert len(marks) == len(payloads.SITES)
    clashes = [
        (a["site"], b["site"])
        for i, a in enumerate(marks)
        for b in marks[i + 1 :]
        if a["panel"] == b["panel"]
        and a["box"][0] < b["box"][2] + MARK_GAP_PX
        and b["box"][0] < a["box"][2] + MARK_GAP_PX
        and a["box"][1] < b["box"][3] + MARK_GAP_PX
        and b["box"][1] < a["box"][3] + MARK_GAP_PX
    ]
    assert clashes == []


BASEMAP = """() => [...document.querySelectorAll("#map svg")].map((panel) => {
  const layer = panel.querySelector(".basemap");
  const marks = [...panel.querySelectorAll(".mark")];
  const counties = [...panel.querySelectorAll(".county")];
  const clear = (label) => {
    const b = label.getBBox();
    return Math.min(...marks.map((g) => {
      const c = g.querySelector("circle");
      const x = Number(c.getAttribute("cx"));
      const y = Number(c.getAttribute("cy"));
      const dx = Math.max(b.x - x, 0, x - (b.x + b.width));
      const dy = Math.max(b.y - y, 0, y - (b.y + b.height));
      return Math.hypot(dx, dy);
    }));
  };
  return {
    panel: panel.id,
    under: marks.every((g) => layer.compareDocumentPosition(g) & Node.DOCUMENT_POSITION_FOLLOWING),
    freeways: panel.querySelectorAll(".freeway").length,
    counties: counties.map((p) => p.dataset.county),
    countyStrokes: counties.map((p) => getComputedStyle(p).stroke),
    inside: marks.map((g) => {
      const c = g.querySelector("circle");
      const at = new DOMPoint(Number(c.getAttribute("cx")), Number(c.getAttribute("cy")));
      const holding = counties.filter((p) => p.isPointInFill(at));
      return [g.dataset.site, holding.map((p) => p.dataset.county)];
    }),
    labels: [...panel.querySelectorAll(".place")].map((t) => [t.textContent, clear(t)]),
  };
})"""
LABEL_CLEAR_PX = 11 + 3


@pytest.mark.parametrize("width", WIDTHS)
def test_the_census_background_sits_under_the_marks_and_fits_them(
    open_at: Opener, width: int
) -> None:
    """Freeways and the city names are drawn under every mark (#296, D-102); both county
    outlines are there but never stroked, and each dot's centre is inside its own county's and
    no other; every city name kept stands clear of every dot."""
    opened = open_at(width)
    panels = opened.page.evaluate(BASEMAP)
    assert [p["panel"] for p in panels] == ["map-metro", "map-inset"]
    for p in panels:
        assert p["under"], p["panel"]
        assert p["freeways"] == 4
        assert p["counties"] == ["013", "021"]
        assert p["countyStrokes"] == ["none", "none"], "outlines for the check, never drawn"
        for site, counties in p["inside"]:
            assert counties == [site[2:5]], (p["panel"], site, counties)
        for name, gap in p["labels"]:
            assert gap >= LABEL_CLEAR_PX, (p["panel"], name, gap)
    assert sum(len(p["labels"]) for p in panels) >= 2
    assert opened.page.locator("#map-credit").is_visible()
    assert "US Census Bureau" in opened.page.locator("#map-credit").inner_text()
    assert opened.outside == []


@pytest.mark.parametrize("width", WIDTHS)
def test_axe_finds_no_wcag_aa_violation(open_at: Opener, width: int) -> None:
    page = open_at(width).page
    report = scan(page)
    keep(f"axe-{width}", page, report)
    ran = {r["id"] for r in report["passes"]} | {r["id"] for r in report["incomplete"]}
    assert ran >= RULES_THAT_MUST_RUN, "axe skipped rules it must run: the scan did too little"
    assert violations(report) == []
