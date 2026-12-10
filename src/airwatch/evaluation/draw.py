"""Draws the write-up's four charts as SVG at build time (#80; D-044, D-094).

`python -m airwatch.evaluation.draw` reads each declared chart's data file in `results/` and
writes `docs/charts/<name>.svg` (gitignored, never committed), before `zensical build`. Every
file is checked first (it exists, fits its schema, agrees with `results.json`), so a refusal
writes nothing. A pending chart draws a visible placeholder, not an error.

The SVG carries the chart's title and alt text as `<title>` and `<desc>` (`chart_text`), and
comes out byte for byte the same on every machine: a fixed hash salt, no date, and text laid out
with matplotlib's own DejaVu Sans. Colours follow one categorical order (model variants blue,
baselines orange), never the rank, and every series is also told apart by a label or marker.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape

import matplotlib
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch, Patch
from matplotlib.transforms import blended_transform_factory
from matplotlib.typing import RcKeyType

from airwatch.errors import ReportableError
from airwatch.evaluation.chart_text import (
    SHOWN,
    agree,
    check,
    desc_element,
    describe,
    is_pending,
    svg_name,
)
from airwatch.evaluation.charts import CHARTS, RESULTS_DIR
from airwatch.evaluation.names import display
from airwatch.observations.metadata import TEST_YEAR

__all__ = ["OUT_DIR", "draw", "draw_all", "main"]

OUT_DIR = Path("docs/charts")

SURFACE = "#ffffff"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
BAND = "#efefef"
VARIANT = "#257de0"
BASELINE = "#f47230"
TEST = "#1757ac"
NEUTRAL = "#9c9c9c"

WIDTH = 7.5
MAE_LABEL = "Mean absolute error (µg/m³)"
MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

RC: dict[RcKeyType, Any] = {
    "svg.hashsalt": "airwatch",
    "svg.fonttype": "none",
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans"],
    "font.size": 9,
    "text.color": INK,
    "axes.edgecolor": AXIS,
    "axes.labelcolor": INK_2,
    "axes.titlecolor": INK_2,
    "axes.titlesize": 9,
    "axes.titlelocation": "left",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.facecolor": SURFACE,
    "axes.axisbelow": True,
    "xtick.color": INK_2,
    "ytick.color": INK_2,
    "figure.facecolor": SURFACE,
    "legend.frameon": False,
    "lines.linewidth": 2,
    "lines.markersize": 6,
}


def _short(key: str) -> str:
    return display(key, "short")


def _figure(name: str, height: float) -> Figure:
    fig = Figure(figsize=(WIDTH, height), layout="constrained")
    fig.suptitle(SHOWN[name].title, x=0.01, ha="left", fontsize=11, fontweight="bold")
    return fig


def _grid(ax: Axes, axis: Literal["x", "y"]) -> None:
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.tick_params(length=0)


def _placeholder(name: str) -> Figure:
    fig = _figure(name, 2.4)
    ax = fig.add_subplot()
    ax.set_axis_off()
    ax.add_patch(
        FancyBboxPatch(
            (0.01, 0.05),
            0.98,
            0.9,
            boxstyle="round,pad=0,rounding_size=0.03",
            transform=ax.transAxes,
            fill=False,
            edgecolor=AXIS,
            linestyle="--",
        )
    )
    ax.text(0.5, 0.6, "Pending", ha="center", va="center", fontsize=16, color=INK_2)
    ax.text(
        0.5,
        0.35,
        f"Drawn from results/{name} once {SHOWN[name].filled_by} fills it.",
        ha="center",
        va="center",
        color=INK_2,
    )
    return fig


def _models(name: str, data: Mapping[str, Any]) -> Figure:
    main, cams = data["panels"]
    test = main["test"]
    rows = [len(main["bars"]) + 1, len(cams["bars"])]
    fig = _figure(name, 1.2 + 0.28 * sum(rows))
    axes = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": rows})
    values = [b["mae"] for p in (main, cams) for b in p["bars"]]
    if test["mae"] is not None:
        values.append(test["mae"])
    right = max(values) * 1.18
    titles = (
        f"Cross-validation, {main['first_year']} to {main['last_year']}",
        "Cross-validation on the rows with a CAMS forecast, "
        f"{cams['first_year']} to {cams['last_year']}",
    )
    for ax, panel, title in zip(axes, (main, cams), titles, strict=True):
        labels = [_short(b["forecaster"]) for b in panel["bars"]]
        maes = [b["mae"] for b in panel["bars"]]
        colors = [VARIANT if b["kind"] == "variant" else BASELINE for b in panel["bars"]]
        if panel is main:
            labels.append(
                f"Test {TEST_YEAR}"
                if test["forecaster"] is None
                else f"{_short(test['forecaster'])}, test {TEST_YEAR}"
            )
            maes.append(test["mae"] if test["mae"] is not None else 0.0)
            colors.append(TEST)
        ys = range(len(labels))
        ax.barh(ys, maes, height=0.62, color=colors, edgecolor=SURFACE, linewidth=2)
        for y, mae in zip(ys, maes, strict=True):
            if panel is main and y == len(maes) - 1 and test["mae"] is None:
                ax.text(right * 0.01, y, "pending", va="center", color=INK_2, style="italic")
            else:
                ax.text(mae + right * 0.01, y, f"{mae:.2f}", va="center")
        ax.set_yticks(list(ys), labels)
        ax.invert_yaxis()
        ax.set_title(title)
        _grid(ax, "x")
    axes[1].set_xlim(0, right)
    axes[1].set_xlabel(f"{MAE_LABEL}, lower is better")
    handles = [Patch(color=VARIANT, label="Model variant"), Patch(color=BASELINE, label="Baseline")]
    if test["mae"] is not None:
        handles.append(Patch(color=TEST, label=f"Test year {TEST_YEAR}"))
    fig.legend(handles=handles, loc="outside lower left", ncols=len(handles))
    return fig


def _months(name: str, data: Mapping[str, Any]) -> Figure:
    fig = _figure(name, 3.9)
    ax = fig.add_subplot()
    xs = list(range(1, 13))
    styles = ((VARIANT, "o", "-"), (BASELINE, "s", "--"))
    top = 0.0
    for forecaster, (color, marker, line) in zip(data["forecasters"], styles, strict=True):
        ys = [m["mae"][forecaster] for m in data["months"]]
        shown = [float("nan") if y is None else y for y in ys]
        top = max([top, *(y for y in ys if y is not None)])
        ax.plot(xs, shown, color=color, marker=marker, linestyle=line, label=_short(forecaster))
    ax.set_xticks(xs, list(MONTH_ABBR))
    ax.set_xlim(0.5, 12.5)
    ax.set_ylim(0, top * 1.15 if top else 1)
    ax.set_ylabel(MAE_LABEL)
    ax.set_title(f"{data['year']}, month by month; under each month, the monitor-days scored")
    below = blended_transform_factory(ax.transData, ax.transAxes)
    for x, month in zip(xs, data["months"], strict=True):
        ax.text(
            x,
            -0.14,
            str(month["rows"]),
            transform=below,
            ha="center",
            va="top",
            fontsize=8,
            color=INK_2,
        )
    _grid(ax, "y")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2)
    return fig


def _offsets(days: Sequence[Mapping[str, Any]]) -> list[int]:
    """Each day's distance in days from the first, so a day missing from the scores is a gap."""
    first = date.fromisoformat(days[0]["day"])
    return [(date.fromisoformat(d["day"]) - first).days for d in days]


def _runs(days: Sequence[Mapping[str, Any]], method: str) -> list[tuple[int, int]]:
    """Each run of consecutive calendar days issued by `method`, as offsets from the first day."""
    runs: list[tuple[int, int]] = []
    for today, day in zip(_offsets(days), days, strict=True):
        if day["method"] != method:
            continue
        if runs and runs[-1][1] == today - 1:
            runs[-1] = (runs[-1][0], today)
        else:
            runs.append((today, today))
    return runs


def _note(name: str, text: str) -> Figure:
    fig = _figure(name, 1.6)
    ax = fig.add_subplot()
    ax.set_axis_off()
    ax.text(0.5, 0.5, text, ha="center", va="center", color=INK_2)
    return fig


def _live(name: str, data: Mapping[str, Any]) -> Figure:
    scored = Counter(d["monitors"] for d in data["days"] if d["mae"] is not None)
    if not scored:
        return _note(name, f"No day scored up to {data['as_of']}.")
    usual_count = scored.most_common(1)[0][0]
    fig = _figure(name, 4.8)
    top, bottom = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    days = data["days"]
    xs = _offsets(days)

    def values(key: str) -> list[float]:
        return [float("nan") if d[key] is None else d[key] for d in days]

    on_top = blended_transform_factory(top.transData, top.transAxes)
    for start, end in _runs(days, "persistence"):
        for ax in (top, bottom):
            ax.axvspan(start - 0.5, end + 0.5, color=BAND, linewidth=0)
        top.text(
            start - 0.5,
            1.0,
            " Persistence launch",
            transform=on_top,
            va="top",
            fontsize=8,
            color=INK_2,
        )
    top.plot(xs, values("forecast_mean"), color=VARIANT, marker="o", label="Forecast, city mean")
    top.plot(
        xs,
        values("actual_mean"),
        color=BASELINE,
        marker="s",
        linestyle="--",
        label="Measured, city mean",
    )
    means = [
        v for key in ("forecast_mean", "actual_mean") for v in values(key) if not math.isnan(v)
    ]
    top.set_ylim(0, max(means, default=1.0) * 1.25)
    top.set_ylabel("PM2.5 (µg/m³)")
    top.set_title(f"Each scored day to {data['as_of']}")
    top.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2)
    maes = values("mae")
    bottom.bar(xs, maes, width=0.7, color=NEUTRAL)
    for x, mae, day in zip(xs, maes, days, strict=True):
        if day["mae"] is not None and day["monitors"] != usual_count:
            bottom.text(
                x, mae, str(day["monitors"]), ha="center", va="bottom", fontsize=7, color=INK_2
            )
    bottom.set_ylabel("Mean error")
    bottom.set_title(
        f"The day's mean error, over {usual_count} monitors unless a count is shown above the bar"
    )
    span = xs[-1] + 1
    bottom.set_xlim(-0.6, span - 0.4)
    first = date.fromisoformat(days[0]["day"])
    ticks = list(range(0, span, 1 + span // 12))
    bottom.set_xticks(ticks, [(first + timedelta(days=k)).strftime("%b %d") for k in ticks])
    for ax in (top, bottom):
        _grid(ax, "y")
    return fig


def _bad_air(name: str, data: Mapping[str, Any]) -> Figure:
    days = data["bad_air_days"]
    if not days:
        return _note(name, f"No bad-air monitor-day in {data['year']}: no share to show.")
    bars = data["bars"]
    fig = _figure(name, 1.3 + 0.32 * len(bars))
    ax = fig.add_subplot()
    ys = range(len(bars))
    shares = [100 * b["recall"] for b in bars]
    colors = [VARIANT, *[BASELINE] * (len(bars) - 1)]
    ax.barh(ys, shares, height=0.62, color=colors, edgecolor=SURFACE, linewidth=2)
    for y, bar, share in zip(ys, bars, shares, strict=True):
        ax.text(share + 1, y, f"{bar['recall']:.0%} ({bar['called']} of {days})", va="center")
    ax.set_yticks(list(ys), [_short(b["forecaster"]) for b in bars])
    ax.invert_yaxis()
    ax.set_xlim(0, 125)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Share of the bad-air monitor-days the forecaster called (%)")
    ax.set_title(
        f"{days} monitor-days in {data['year']} rated Unhealthy for Sensitive Groups or worse "
        f"(AQI {data['usg_aqi']} and above)"
    )
    _grid(ax, "x")
    return fig


DRAWERS: Mapping[str, Callable[[str, Mapping[str, Any]], Figure]] = {
    "chart_models.json": _models,
    "chart_months.json": _months,
    "chart_live.json": _live,
    "chart_bad_air.json": _bad_air,
}

ROOT_TAG = re.compile(r"<svg\b[^>]*>")


def _accessible(svg: str, title: str, alt: str) -> str:
    tag = ROOT_TAG.search(svg)
    if tag is None:
        raise ReportableError("the drawn chart has no svg element")
    opened = tag.group(0).replace(
        "<svg ", '<svg role="img" aria-labelledby="chart-title chart-desc" '
    )
    labels = f'\n <title id="chart-title">{escape(title)}</title>\n {desc_element(alt)}'
    return svg[: tag.start()] + opened + labels + svg[tag.end() :]


def draw(name: str, data: Mapping[str, Any]) -> bytes:
    """Chart `name` drawn from `data` as SVG bytes, with its title and alt text inside."""
    if name not in DRAWERS:
        raise ReportableError(f"{name} is not a declared chart")
    with matplotlib.rc_context(RC):
        pending = name != "chart_models.json" and is_pending(name, data)
        fig = _placeholder(name) if pending else DRAWERS[name](name, data)
        buffer = io.StringIO()
        fig.savefig(buffer, format="svg", metadata={"Date": None, "Creator": None})
    svg = _accessible(buffer.getvalue(), SHOWN[name].title, describe(name, data))
    return svg.encode("utf-8")


def _read(results_dir: Path, name: str) -> dict[str, Any]:
    path = results_dir / name
    if not path.is_file():
        raise ReportableError(f"{name}: no data file in results/ (D-094)")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def draw_all(results_dir: Path = RESULTS_DIR, out_dir: Path = OUT_DIR) -> list[Path]:
    """Check every declared chart's data, then draw each into `out_dir`; a refusal writes none."""
    results = _read(results_dir, "results.json")
    checked = {}
    for name in CHARTS:
        data = _read(results_dir, name)
        check(name, data)
        agree(name, data, results)
        checked[name] = data
    drawn = {name: draw(name, data) for name, data in checked.items()}
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, svg in drawn.items():
        path = out_dir / svg_name(name)
        path.write_bytes(svg)
        paths.append(path)
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    """Draw every chart from `results/` into `docs/charts/`; 1 on a refusal, named."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    try:
        paths = draw_all(args.results_dir, args.out)
    except ReportableError as exc:
        print(exc, file=sys.stderr)  # noqa: T201
        return 1
    print(f"drew {len(paths)} charts into {args.out.as_posix()}")  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
