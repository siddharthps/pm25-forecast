"""The public page keeps AirNow's terms and our own rules (#14, T7; D-025, D-028, D-036).

D-025's obligations, each checked on the page's text:

1. AirNow values are labelled "preliminary, not validated";
2. the forecast is "experimental model forecast, not an official air quality forecast", with a
   link to AirNow.gov;
3. the reporting agencies and EPA AirNow are credited, with a link to AirNow's partners page;
4. AQI colours come from EPA's table, in one place (airwatch.aqi via the JSON), never the site.

And: every planned data source is credited (owner, D-036); no outside scripts or styles; data
is never written as HTML; the page reads the public bucket named in the settings.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from airwatch.aqi import CATEGORIES
from airwatch.config import Settings
from airwatch.forecast.publish import check_public
from airwatch.monitoring import weekly
from airwatch.observations.sites import AGENCIES
from airwatch.weather.bulk import ERA5_YEARS

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
HTML = (SITE / "index.html").read_text(encoding="utf-8")
JS = (SITE / "app.js").read_text(encoding="utf-8")
CSS = (SITE / "style.css").read_text(encoding="utf-8")
TEXT = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", HTML))


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found.append((tag, dict(attrs)))


def tags(name: str) -> list[dict[str, str | None]]:
    parser = Tags()
    parser.feed(HTML)
    return [attrs for tag, attrs in parser.found if tag == name]


def test_every_airnow_section_is_labelled_preliminary() -> None:
    assert TEXT.count("Preliminary, not validated") == 5, (
        "tomorrow, monitors, history, the track record's two charts"
    )


def test_the_forecast_is_labelled_experimental_with_a_link_to_airnow() -> None:
    assert "Experimental model forecast, not an official air quality forecast." in TEXT
    assert "https://www.airnow.gov/" in [a.get("href") for a in tags("a")]


def test_agencies_and_airnow_are_credited() -> None:
    for agency in AGENCIES:
        assert agency in TEXT, agency
    assert "U.S. EPA AirNow program" in TEXT
    assert "https://www.airnow.gov/partners/" in [a.get("href") for a in tags("a")]


CREDITS_HTML = HTML.split('<section aria-labelledby="credits-heading"')[1].split("</section>")[0]
CREDITS = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", CREDITS_HTML))
C3S_NOTICE = (
    "Generated using Copernicus Climate Change Service information "
    f"{ERA5_YEARS[0]}\N{EN DASH}{ERA5_YEARS[-1]}"
)
NOT_RESPONSIBLE = (
    "Neither the European Commission nor ECMWF is responsible for any use that may be made of "
    "the Copernicus information or data it contains."
)


def test_the_credits_describe_each_source_as_it_is_used_now() -> None:
    """#301: no source is still "being added". The weather is a model input: ERA5 history
    trained it and GFS forecasts feed each day's run, both through Open-Meteo. ERA5 is C3S
    data, credited with the Copernicus licence's notice (v1.2, 5.1.1) for its years and the
    5.1.3 statement."""
    assert "being added" not in CREDITS
    items = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", li)) for li in CREDITS_HTML.split("<li>")]
    weather = [li for li in items if "Open-Meteo" in li and "CC BY 4.0" in li]
    assert len(weather) == 1
    for words in ("model inputs", "ERA5", "GFS", "Copernicus Climate Change Service (C3S)"):
        assert words in weather[0], words
    assert C3S_NOTICE in CREDITS
    assert NOT_RESPONSIBLE in CREDITS


def test_every_planned_source_is_credited() -> None:
    for source in ("EPA AirNow", "EPA Air Quality System (AQS)", "Open-Meteo", "CC BY 4.0"):
        assert source in TEXT, source
    assert "Copernicus Atmosphere Monitoring Service (CAMS)" in TEXT


def test_no_aqi_colour_is_typed_into_the_site() -> None:
    for category in CATEGORIES:
        for text in (HTML, JS, CSS):
            assert category.hex not in text.lower(), category.name


def test_the_page_loads_nothing_from_other_sites() -> None:
    sources = [s.get("src") or "" for s in tags("script")]
    styles = [s.get("href") or "" for s in tags("link") if s.get("rel") == "stylesheet"]
    assert sources == ["app.js"]
    assert styles == ["style.css"]
    csp = next(m for m in tags("meta") if m.get("http-equiv") == "Content-Security-Policy")
    policy = csp.get("content") or ""
    assert "script-src 'self'" in policy
    assert f"connect-src 'self' https://{Settings.model_fields['public_bucket'].default}" in policy


def test_data_is_never_written_as_html() -> None:
    for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert risky not in JS, risky


def test_the_page_reads_the_public_bucket_from_the_settings() -> None:
    bucket = Settings.model_fields["public_bucket"].default
    assert f'DATA_BASE = "https://{bucket}.s3.amazonaws.com/"' in JS


def test_the_page_works_at_phone_width() -> None:
    viewport = next(m for m in tags("meta") if m.get("name") == "viewport")
    assert viewport.get("content") == "width=device-width, initial-scale=1"
    assert ".scroll" in CSS
    assert "overflow-x: auto" in CSS
    assert tags("html")[0].get("lang") == "en"


def test_the_heading_never_says_tomorrow() -> None:
    """The page may be read after the forecast day has started, so the day is named."""
    for text in (HTML, JS):
        assert "Tomorrow" not in text
        assert "tomorrow:" not in text.lower()


def _hue_and_saturation(hex_colour: str) -> tuple[float, float]:
    import colorsys  # noqa: PLC0415

    r, g, b = (int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    h, _, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s


def test_the_pages_own_colours_never_look_like_an_aqi_category() -> None:
    colours = re.findall(r"#[0-9a-fA-F]{6}\b", CSS)
    assert colours, "the palette is found"
    for colour in colours:
        hue, saturation = _hue_and_saturation(colour)
        assert saturation < 0.15 or 190 <= hue <= 235, colour


def test_the_pages_drift_fixture_is_a_real_public_verdict() -> None:
    """The JavaScript tests' drift file passes the public schema and its notice is the run's."""
    fixture = json.loads((ROOT / "tests/site/fixtures/drift_latest.json").read_text("utf-8"))
    check_public(fixture, weekly.SCHEMA)
    assert fixture["notice"] == weekly.NOTICE
    assert fixture["drifted"] == [c["column"] for c in fixture["columns"] if c["drifted"]]


def test_the_drift_panel_is_inside_the_hidden_content() -> None:
    """It shows only with the forecast, and the page itself stays off until go-live (D-036)."""
    content = HTML.index('<div id="content" hidden>')
    panel = HTML.index('<section aria-labelledby="drift-heading"')
    credits = HTML.index('<section aria-labelledby="credits-heading"')
    assert content < panel < credits
    assert '<tbody id="drift-columns"></tbody>' in HTML


def test_every_scrolling_table_can_be_reached_and_named_by_keyboard() -> None:
    """#284 (WCAG 2.1.1): at 320 px a wide table scrolls inside its box, so the box takes the
    keyboard's focus and is a region named by its section's heading. Found by #280's check."""
    boxes = 0
    for section in HTML.split("<section ")[1:]:
        heading = re.match(r'aria-labelledby="([\w-]+)"', section)
        assert heading is not None
        parser = Tags()
        parser.feed(section.split("</section>")[0])
        for _tag, attrs in parser.found:
            if "scroll" in (attrs.get("class") or "").split():
                boxes += 1
                assert attrs.get("tabindex") == "0", heading.group(1)
                assert attrs.get("role") == "region", heading.group(1)
                assert attrs.get("aria-labelledby") == heading.group(1)
    assert boxes == 5, "monitors, recent forecasts, the two track charts, the input check"
    assert re.search(r"\.scroll:focus-visible \{\n  outline: 3px solid var\(--link\);", CSS)
