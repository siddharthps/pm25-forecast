"""The four charts' words and rules, without the drawing (#80; D-044, D-092, D-094).

One home for what the pages and the drawing share, kept free of matplotlib so the docs macros
can import it:

- `SHOWN`: each declared chart's page, its title (the question it answers) and what fills it;
- `is_pending` and `agree`: a chart is pending exactly while its `results.json` leaf is null
  (`headline.test_mae` for charts 1, 2 and 4, `live.as_of` for chart 3); a half-filled file, or
  one disagreeing with `results.json`, is refused, so a stale placeholder can't reach the site;
- `describe`: the alt text, every value from the data, µg/m³ to two decimals (STYLE.md).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any
from xml.sax.saxutils import escape

from airwatch.errors import ReportableError
from airwatch.evaluation.charts import CHARTS, check
from airwatch.evaluation.names import display
from airwatch.observations.metadata import TEST_YEAR

__all__ = ["SHOWN", "Shown", "agree", "check", "desc_element", "describe", "is_pending", "svg_name"]

T27 = "T27's single test read"
T29 = "the live snapshot at the end of T29's window"


@dataclass(frozen=True)
class Shown:
    page: str
    title: str
    filled_by: str
    leaf: tuple[str, str]


SHOWN: Mapping[str, Shown] = MappingProxyType(
    {
        "chart_models.json": Shown(
            "models.md",
            "How each model's error compares with the baselines",
            T27,
            ("headline", "test_mae"),
        ),
        "chart_months.json": Shown(
            "models.md",
            "How the error changes month by month over the test year",
            T27,
            ("headline", "test_mae"),
        ),
        "chart_live.json": Shown(
            "live.md", "How the live forecast tracked what happened", T29, ("live", "as_of")
        ),
        "chart_bad_air.json": Shown(
            "models.md",
            "How many bad-air days each forecaster saw coming",
            T27,
            ("headline", "test_mae"),
        ),
    }
)


def svg_name(name: str) -> str:
    """The drawn file's name for chart data file `name`."""
    if name not in CHARTS:
        raise ReportableError(f"{name} is not a declared chart")
    return name.removesuffix(".json") + ".svg"


def _all_or_none(name: str, nulls: list[bool]) -> bool:
    if all(nulls):
        return True
    if any(nulls):
        raise ReportableError(f"{name}: part pending, part filled")
    return False


def is_pending(name: str, data: Mapping[str, Any]) -> bool:
    """Whether chart file `name` is still its pending shape; a half-filled one is refused."""
    if name == "chart_models.json":
        test = data["panels"][0]["test"]
        return _all_or_none(name, [test["forecaster"] is None, test["mae"] is None])
    if name == "chart_months.json":
        return _all_or_none(name, [m["rows"] is None for m in data["months"]])
    if name == "chart_bad_air.json":
        called = [bar["called"] is None for bar in data["bars"]]
        return _all_or_none(name, [data["bad_air_days"] is None, *called])
    if name == "chart_live.json":
        return _all_or_none(name, [data["as_of"] is None, not data["days"]])
    raise ReportableError(f"{name} is not a declared chart")


def agree(name: str, data: Mapping[str, Any], results: Mapping[str, Any]) -> None:
    """Refuse chart file `name` unless it is pending exactly while its results leaf is null."""
    shown = SHOWN[name]
    section, key = shown.leaf
    leaf = f"{section}.{key}"
    filled = results[section][key] is not None
    waiting = is_pending(name, data)
    if waiting and filled:
        raise ReportableError(f"{name} is pending, but results.json's {leaf} is filled")
    if not waiting and not filled:
        raise ReportableError(f"{name} holds a result, but results.json's {leaf} is null")


def _n(value: float) -> str:
    return f"{value:.2f}"


def _short(key: str) -> str:
    return display(key, "short")


def _models(data: Mapping[str, Any]) -> str:
    main, cams = data["panels"]
    parts = ["Mean absolute error in µg/m³, lower is better."]
    for panel, label in (
        (main, "Cross-validation"),
        (cams, "Cross-validation on the rows with a CAMS forecast"),
    ):
        bars = ", ".join(f"{_short(b['forecaster'])} {_n(b['mae'])}" for b in panel["bars"])
        parts.append(f"{label}, {panel['first_year']} to {panel['last_year']}: {bars}.")
    test = main["test"]
    if test["mae"] is None:
        parts.append(f"Test year {TEST_YEAR}: pending until {T27}.")
    else:
        parts.append(f"Test year {TEST_YEAR}, {_short(test['forecaster'])}: {_n(test['mae'])}.")
    return " ".join(parts)


MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def _months(data: Mapping[str, Any]) -> str:
    parts = [f"Mean absolute error in µg/m³ in {data['year']}, with the monitor-days scored."]
    for month in data["months"]:
        label = MONTHS[month["month"] - 1]
        if not month["rows"]:
            parts.append(f"{label}: no monitor-days.")
            continue
        maes = ", ".join(f"{_short(f)} {_n(month['mae'][f])}" for f in data["forecasters"])
        parts.append(f"{label}: {maes}, {month['rows']} monitor-days.")
    return " ".join(parts)


def _bad_air(data: Mapping[str, Any]) -> str:
    rated = f"Unhealthy for Sensitive Groups or worse (AQI {data['usg_aqi']} and above)"
    if not data["bad_air_days"]:
        return f"No monitor-day in {data['year']} was rated {rated}, so there is no share to show."
    bars = ", ".join(
        f"{_short(b['forecaster'])} {b['recall']:.0%} ({b['called']})" for b in data["bars"]
    )
    return (
        f"{data['bad_air_days']} monitor-days in {data['year']} were rated {rated}. "
        f"The share each forecaster called: {bars}."
    )


def _live(data: Mapping[str, Any]) -> str:
    parts = [
        "City means in µg/m³ of the forecast and of the measured value, "
        f"each day to {data['as_of']}."
    ]
    for day in data["days"]:
        who = f"{day['day']}, {_short(day['method'])}"
        if day["mae"] is None:
            parts.append(f"{who}: not scored.")
            continue
        parts.append(
            f"{who}: forecast {_n(day['forecast_mean'])}, measured {_n(day['actual_mean'])}, "
            f"mean error {_n(day['mae'])} over {day['monitors']} monitors."
        )
    return " ".join(parts)


DESCRIBERS = {
    "chart_models.json": _models,
    "chart_months.json": _months,
    "chart_live.json": _live,
    "chart_bad_air.json": _bad_air,
}


def describe(name: str, data: Mapping[str, Any]) -> str:
    """Chart `name`'s alt text: its title, then what it shows, every value from `data`."""
    shown = SHOWN.get(name)
    if shown is None:
        raise ReportableError(f"{name} is not a declared chart")
    if name != "chart_models.json" and is_pending(name, data):
        body = f"Pending until {shown.filled_by}."
    else:
        body = DESCRIBERS[name](data)
    return f"{shown.title}. {body}"


def desc_element(alt: str) -> str:
    """The SVG `<desc>` holding `alt`; the docs macro looks for it to spot a stale drawing."""
    return f'<desc id="chart-desc">{escape(alt)}</desc>'
