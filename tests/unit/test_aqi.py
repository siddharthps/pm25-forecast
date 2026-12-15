"""PM2.5 AQI (#14, T7): every expected value comes from EPA's AQI Technical Assistance Document.

Source: *Technical Assistance Document for the Reporting of Daily Air Quality - the Air Quality
Index (AQI)*, EPA-403/B-26-003, May 2026 (read 2026-11-19):

- p. 13: truncate PM2.5 to 1 decimal place; Equation 1 (linear between breakpoints); round the
  index to the nearest integer; use the highest concentration among the reporting area's
  monitors;
- p. 14, Table 6: the PM2.5 24-hour breakpoints; footnote 4: above AQI 500, use Equation 1 with
  the AQI 500 concentration (325.4 ug/m3);
- p. 15: the worked example, PM2.5 35.9 -> 102;
- p. 4, Table 2: the standard AQI colours (required; ColorVision Assist colours are optional).
"""

import pytest

from airwatch.aqi import (
    CATEGORIES,
    Category,
    aqi_category,
    pm25_aqi,
    round_index,
    text_color,
    truncate_pm25,
)


@pytest.mark.parametrize(
    ("raw", "truncated"),
    [(9.09, 9.0), (9.1, 9.1), (35.49, 35.4), (0.06, 0.0), (125.4999, 125.4), (12.0, 12.0)],
)
def test_pm25_is_truncated_not_rounded(raw: float, truncated: float) -> None:
    assert truncate_pm25(raw) == truncated


@pytest.mark.parametrize(
    ("pm25", "aqi"),
    [
        (0.0, 0),
        pytest.param(9.0, 50, id="top of Good"),
        pytest.param(9.1, 51, id="bottom of Moderate"),
        (35.4, 100),
        pytest.param(35.5, 101, id="bottom of Unhealthy for Sensitive Groups"),
        pytest.param(35.9, 102, id="the TAD's worked example, p. 15"),
        (55.4, 150),
        (55.5, 151),
        (125.4, 200),
        (125.5, 201),
        (225.4, 300),
        (225.5, 301),
        pytest.param(325.4, 500, id="footnote 4: the AQI 500 concentration"),
        pytest.param(425.4, 699, id="above 500: the 301-500 segment, extended"),
        pytest.param(9.09, 50, id="truncated to 9.0 first"),
    ],
)
def test_pm25_to_aqi_follows_table_6(pm25: float, aqi: int) -> None:
    assert pm25_aqi(pm25) == aqi


def test_half_points_round_up_as_in_the_tad() -> None:
    assert round_index(125.5) == 126
    assert round_index(125.4999) == 125


@pytest.mark.parametrize(("value", "index"), [(50.5, 51), (0.5, 1), (2.5, 3), (100.5, 101)])
def test_a_half_above_an_even_index_still_rounds_up(value: float, index: int) -> None:
    assert round_index(value) == index


def test_a_negative_mean_reads_as_zero() -> None:
    assert pm25_aqi(-0.4) == 0


def test_the_six_categories_and_their_standard_colours() -> None:
    assert [(c.name, c.low, c.high, c.rgb) for c in CATEGORIES] == [
        ("Good", 0, 50, (0, 228, 0)),
        ("Moderate", 51, 100, (255, 255, 0)),
        ("Unhealthy for Sensitive Groups", 101, 150, (255, 126, 0)),
        ("Unhealthy", 151, 200, (255, 0, 0)),
        ("Very Unhealthy", 201, 300, (143, 63, 151)),
        ("Hazardous", 301, None, (126, 0, 35)),
    ]
    assert [c.hex for c in CATEGORIES] == [
        "#00e400",
        "#ffff00",
        "#ff7e00",
        "#ff0000",
        "#8f3f97",
        "#7e0023",
    ]


@pytest.mark.parametrize(
    ("aqi", "name"),
    [
        (0, "Good"),
        (50, "Good"),
        (51, "Moderate"),
        (101, "Unhealthy for Sensitive Groups"),
        (200, "Unhealthy"),
        (300, "Very Unhealthy"),
        (301, "Hazardous"),
        (699, "Hazardous"),
    ],
)
def test_each_index_falls_in_one_category(aqi: int, name: str) -> None:
    assert aqi_category(aqi).name == name


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Good", "#000000"),
        ("Moderate", "#000000"),
        ("Unhealthy for Sensitive Groups", "#000000"),
        pytest.param("Unhealthy", "#000000", id="red: black 5.25 to 1 beats white 4.0 to 1"),
        ("Very Unhealthy", "#ffffff"),
        ("Hazardous", "#ffffff"),
    ],
)
def test_text_on_each_colour_uses_the_higher_contrast(name: str, text: str) -> None:
    category = next(c for c in CATEGORIES if c.name == name)
    assert text_color(category) == text


@pytest.mark.parametrize(
    ("rgb", "luminance"),
    [
        pytest.param((255, 255, 255), 1.0, id="white"),
        pytest.param((0, 0, 0), 0.0, id="black"),
        pytest.param((255, 0, 0), 0.2126, id="red: its coefficient"),
        pytest.param((0, 255, 0), 0.7152, id="green: its coefficient"),
        pytest.param((0, 0, 255), 0.0722, id="blue: its coefficient"),
        pytest.param((128, 128, 128), 0.2158605, id="mid grey, the curved segment"),
        pytest.param((5, 5, 5), 5 / 255 / 12.92, id="dark grey, the linear segment"),
    ],
)
def test_luminance_matches_wcag_reference_values(
    rgb: tuple[int, int, int], luminance: float
) -> None:
    from airwatch.aqi import _luminance  # noqa: PLC0415

    assert _luminance(rgb) == pytest.approx(luminance, rel=1e-6, abs=1e-12)


def _wcag_luminance(rgb: tuple[int, int, int], cut: float) -> float:
    """WCAG 2.2's relative luminance (W3C Recommendation, 12 December 2024), the cut given."""

    def channel(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= cut else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _one_channel(position: int, v: int) -> tuple[int, int, int]:
    rgb = [0, 0, 0]
    rgb[position] = v
    return (rgb[0], rgb[1], rgb[2])


@pytest.mark.parametrize("position", [0, 1, 2], ids=["red", "green", "blue"])
def test_every_channel_value_gives_the_luminance_of_wcag_s_pre_2021_cut(position: int) -> None:
    """#321: no integer v has v / 255 in (0.03928, 0.04045], so the cut's update changes no
    luminance, hence no published text colour."""
    from airwatch.aqi import _luminance  # noqa: PLC0415

    for v in range(256):
        rgb = _one_channel(position, v)
        assert _luminance(rgb) == _wcag_luminance(rgb, 0.03928), v


@pytest.mark.parametrize("category", CATEGORIES, ids=lambda c: c.name)
def test_each_category_colour_has_the_luminance_of_wcag_s_pre_2021_cut(category: Category) -> None:
    from airwatch.aqi import _luminance  # noqa: PLC0415

    assert _luminance(category.rgb) == _wcag_luminance(category.rgb, 0.03928)


def test_the_two_cuts_differ_only_between_integer_channel_values() -> None:
    """The reference tells the two cuts apart, just never on a whole channel value."""
    s = 0.04
    old = s / 12.92
    new = ((s + 0.055) / 1.055) ** 2.4
    assert old != new
    assert [v for v in range(256) if 0.03928 < v / 255 <= 0.04045] == []


def test_the_scale_table_for_the_page_lists_all_six_categories_in_order() -> None:
    from airwatch.aqi import aqi_scale  # noqa: PLC0415

    scale = aqi_scale()
    assert [s["name"] for s in scale] == [c.name for c in CATEGORIES]
    assert scale[0] == {
        "name": "Good",
        "low": 0,
        "high": 50,
        "color": "#00e400",
        "text_color": "#000000",
    }
    assert scale[-1]["high"] == 500
