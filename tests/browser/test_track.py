"""The page's track-record charts in a real browser (#31, D-097, D-103).

The page reads the fixture's `track.json`, built by `track.build` from a persistence launch, a
change to the model and an unscored day, longer than the 60 days the charts show. Every
expectation is worked out here from the payload, apart from the page's code.
"""

import itertools
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser

from airwatch.forecast import track
from tests.browser import payloads
from tests.browser.page import (
    DATA,
    DESKTOP_WIDTH,
    SITE,
    WIDTHS,
    Opener,
    box_widths,
    open_page,
    serve,
    stage,
)

pytestmark = pytest.mark.browser

APP = (SITE / "app.js").read_text(encoding="utf-8")
LAUNCH = payloads.LAUNCH_METHOD
LINES = ("issued", "persistence", "cams", "climatology")
NOTICE = "Contains modified Copernicus Atmosphere Monitoring Service information 2026"
NOT_RESPONSIBLE = (
    "Neither the European Commission nor ECMWF is responsible for any use that may be made of "
    "the Copernicus information or data it contains."
)
LABEL_GAP_PX = 2
MISSING_FILE = "Failed to load resource: the server responded with a status of 404 (File not found)"
OPEN_ALL = "(ds) => ds.forEach((d) => (d.open = true))"


def _constant(name: str) -> str:
    found = re.search(rf'^export const {name} = "?([^";]+)"?;$', APP, re.M)
    assert found is not None, name
    return found.group(1)


SHOWN = int(_constant("TRACK_SHOWN_DAYS"))
UNAVAILABLE = _constant("TRACK_UNAVAILABLE")


def _shown() -> dict[str, Any]:
    payload = payloads.payloads()[track.TRACK_KEY]
    last = date.fromisoformat(payload["days"][-1]["day"])
    first = (last - timedelta(days=SHOWN - 1)).isoformat()
    return {
        "days": [d for d in payload["days"] if d["day"] >= first],
        "rolling": [p for p in payload["rolling"] if p["day"] >= first],
    }


CHARTS = """() => Object.fromEntries(["track-forecast", "track-rolling"].map((id) => {
  const svg = document.getElementById(id);
  return [id, {
    visible: svg.checkVisibility(),
    label: svg.getAttribute("aria-label") ?? "",
    hits: [...svg.querySelectorAll("rect.hit")].map((r) => r.dataset.day),
    lines: [...svg.querySelectorAll("[data-line]")].map((p) =>
      [p.dataset.line, p.dataset.days.split(",")]),
    bands: [...svg.querySelectorAll("rect.launch")].map((r) => [r.dataset.first, r.dataset.last]),
    ticks: [...svg.querySelectorAll("text.date")].map((t) => {
      const b = t.getBBox();
      return [b.x, b.x + b.width];
    }),
  }];
}))"""


@pytest.mark.parametrize("width", WIDTHS)
def test_both_charts_show_every_scored_day_of_the_latest_60(open_at: Opener, width: int) -> None:
    """One hover column per scored day and per rolling point in the window, a spoken summary,
    and the folded tables holding the same rows."""
    opened = open_at(width)
    page = opened.page
    shown = _shown()
    charts = page.evaluate(CHARTS)
    days = [d["day"] for d in shown["days"]]
    points = [p["day"] for p in shown["rolling"]]
    assert len(payloads.payloads()[track.TRACK_KEY]["days"]) > len(days) > 0
    assert charts["track-forecast"]["visible"]
    assert charts["track-rolling"]["visible"]
    assert charts["track-forecast"]["hits"] == days
    assert charts["track-rolling"]["hits"] == points
    for chart in charts.values():
        assert chart["label"].startswith("Chart of ")
    page.locator(".chart details").evaluate_all(OPEN_ALL)
    assert page.locator("#track-forecast-rows tr").count() == len(days)
    assert page.locator("#track-rolling-rows tr").count() == len(points)
    assert page.locator("#track-unavailable").is_hidden()
    assert opened.problems == []


def test_the_issued_line_is_drawn_on_model_days_only(open_at: Opener) -> None:
    """On a persistence-issued day the issued forecast was persistence's own, so only the
    persistence line is drawn there (D-103); each baseline runs through both periods."""
    shown = _shown()
    launch = {p["day"] for p in shown["rolling"] if p["method"] == LAUNCH}
    model = {p["day"] for p in shown["rolling"] if p["method"] != LAUNCH}
    assert launch and model, "the fixture must reach the chart with both periods"
    lines = open_at(DESKTOP_WIDTH).page.evaluate(CHARTS)["track-rolling"]["lines"]
    drawn: dict[str, set[str]] = {name: set() for name in LINES}
    for name, days in lines:
        drawn[name] |= set(days)
    assert drawn["issued"] == model
    for name in LINES[1:]:
        assert drawn[name] == launch | model, name


def test_no_line_joins_across_a_missing_day(open_at: Opener) -> None:
    lines = open_at(DESKTOP_WIDTH).page.evaluate(CHARTS)
    assert all(chart["lines"] for chart in lines.values()), "no line drawn: nothing to check"
    for chart in lines.values():
        for name, days in chart["lines"]:
            for a, b in itertools.pairwise(days):
                gap = date.fromisoformat(b) - date.fromisoformat(a)
                assert gap == timedelta(days=1), (name, a, b)


def test_the_persistence_band_covers_the_launch_days_on_both_charts(open_at: Opener) -> None:
    shown = _shown()
    launch = [d["day"] for d in shown["days"] if d["method"] == LAUNCH]
    charts = open_at(DESKTOP_WIDTH).page.evaluate(CHARTS)
    for chart in charts.values():
        assert chart["bands"] == [[launch[0], launch[-1]]]


@pytest.mark.parametrize("width", WIDTHS)
def test_no_two_date_labels_overlap(open_at: Opener, width: int) -> None:
    charts = open_at(width).page.evaluate(CHARTS)
    for name, chart in charts.items():
        ticks = chart["ticks"]
        assert len(ticks) >= 2, name
        for (_, right), (left, _) in itertools.pairwise(ticks):
            assert left - right >= LABEL_GAP_PX, (name, width, ticks)


def test_the_cams_credit_sits_beside_its_chart(open_at: Opener) -> None:
    """The Copernicus licence's notice and disclaimer (v1.2, 5.1.2 and 5.1.3) and the link to
    Open-Meteo (CC BY 4.0: a link next to any place its data are shown)."""
    page = open_at(DESKTOP_WIDTH).page
    credit = page.locator("#track-credit")
    assert credit.is_visible()
    text = " ".join(credit.inner_text().split())
    assert NOTICE in text
    assert NOT_RESPONSIBLE in text
    assert credit.locator('a[href="https://open-meteo.com/"]').count() == 1


def test_the_numbers_tables_fit_their_boxes_at_desktop_width(open_at: Opener) -> None:
    page = open_at(DESKTOP_WIDTH).page
    page.locator(".chart details").evaluate_all(OPEN_ALL)
    widths = box_widths(page)
    opened = {k: v for k, v in widths.items() if k in {"track-heading", "rolling-heading"}}
    assert set(opened) == {"track-heading", "rolling-heading"}
    assert {k: v for k, v in opened.items() if v[0] > v[1]} == {}


def test_without_track_json_the_section_says_so_and_the_rest_is_shown(
    browser: Browser, tmp_path: Path
) -> None:
    """The live case of 2026-12-11 (#291): no track.json to read, the forecast shown all the
    same, and the section saying so."""
    stage(tmp_path)
    (tmp_path / DATA / track.TRACK_KEY).unlink()
    with serve(tmp_path) as origin:
        context = browser.new_context(viewport={"width": 360, "height": 800})
        try:
            opened = open_page(context, origin)
            page = opened.page
            assert page.locator("#track-unavailable").inner_text() == UNAVAILABLE
            assert page.locator("#track-charts").is_hidden()
            assert page.locator("#rolling-section").is_hidden()
            assert page.locator("#monitors tr").count() == len(payloads.FORECASTS)
            assert opened.problems == [
                f"HTTP 404: {origin}{DATA}/{track.TRACK_KEY}",
                f"console error: {MISSING_FILE}",
            ]
        finally:
            context.close()
