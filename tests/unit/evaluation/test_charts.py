"""Charts 2 to 4's data (#79; D-044, D-092), on made-up rows and scores only.

Each builder reproduces a hand-computed answer first. Charts 2 and 4 hold test-period values,
so they need T27's key (D-091) and refuse a row outside 2025, a blank or a missing column; chart
4's recall is `cv.score`'s own. Chart 3 keeps the score's own MAE beside the city means and
refuses a day past the snapshot or a day twice. The four declared charts each have one writer.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import charts, results
from airwatch.evaluation.guard import TestPeriodError, TestRead
from airwatch.training.cv import USG_AQI, score
from tests.unit.evaluation.test_results import make_reports

KEY = TestRead()


def _rows(table: list[tuple[date, float, float, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        table, columns=["target_day", "label", "tcn", "persistence", "climatology", "cams"]
    ).assign(site_id=[f"s{k}" for k in range(len(table))])


MONTH_ROWS = _rows(
    [
        (date(2025, 1, 3), 10.0, 12.0, 10.0, 9.0, 9.0),
        (date(2025, 1, 30), 20.0, 18.0, 25.0, 9.0, 9.0),
        (date(2025, 3, 8), 5.0, 6.0, 3.0, 9.0, 9.0),
    ]
)
BAD_AIR_ROWS = _rows(
    [
        (date(2025, 7, 1), 40.0, 36.0, 10.0, 10.0, 40.0),
        (date(2025, 7, 2), 50.0, 20.0, 50.0, 10.0, 40.0),
        (date(2025, 7, 3), 10.0, 40.0, 50.0, 10.0, 40.0),
        (date(2025, 7, 4), 60.0, 70.0, 10.0, 10.0, 40.0),
    ]
)


def test_the_declared_charts_are_d044s_four_in_order() -> None:
    assert charts.CHARTS == (
        "chart_models.json",
        "chart_months.json",
        "chart_live.json",
        "chart_bad_air.json",
    )


def test_months_matches_a_hand_computed_answer() -> None:
    got = charts.months(MONTH_ROWS, "tcn", key=KEY)
    assert (got["year"], got["forecasters"]) == (2025, ["tcn", "persistence"])
    assert [m["month"] for m in got["months"]] == list(range(1, 13))
    assert got["months"][0] == {"month": 1, "rows": 2, "mae": {"tcn": 2.0, "persistence": 2.5}}
    assert got["months"][2] == {"month": 3, "rows": 1, "mae": {"tcn": 1.0, "persistence": 2.0}}
    empty = {"tcn": None, "persistence": None}
    assert got["months"][1] == {"month": 2, "rows": 0, "mae": empty}
    assert all(m == {"month": m["month"], "rows": 0, "mae": empty} for m in got["months"][3:])


def test_months_reads_the_month_whatever_the_row_order() -> None:
    shuffled = MONTH_ROWS.iloc[[2, 0, 1]].reset_index(drop=True)
    assert charts.months(shuffled, "tcn", key=KEY) == charts.months(MONTH_ROWS, "tcn", key=KEY)


def test_bad_air_matches_a_hand_computed_answer() -> None:
    got = charts.bad_air(BAD_AIR_ROWS, "tcn", key=KEY)
    assert (got["year"], got["usg_aqi"], got["bad_air_days"]) == (2025, 101, 3)
    assert got["bars"] == [
        {"forecaster": "tcn", "called": 2, "recall": 2 / 3},
        {"forecaster": "persistence", "called": 1, "recall": 1 / 3},
        {"forecaster": "climatology", "called": 0, "recall": 0.0},
        {"forecaster": "cams", "called": 3, "recall": 1.0},
    ]


def test_bad_air_recall_is_cv_scores_own() -> None:
    got = charts.bad_air(BAD_AIR_ROWS, "tcn", key=KEY)
    y = BAD_AIR_ROWS["label"].to_numpy(float)
    base = BAD_AIR_ROWS["persistence"].to_numpy(float)
    for bar in got["bars"]:
        scored = score(y, BAD_AIR_ROWS[bar["forecaster"]].to_numpy(float), base)
        assert (bar["recall"], got["bad_air_days"]) == (scored["usg_recall"], scored["usg_days"])
    assert got["usg_aqi"] == USG_AQI


def test_bad_air_counts_the_days_called_exactly_where_recall_isnt() -> None:
    days = [date(2025, 8, 1) + timedelta(days=k) for k in range(49)]
    called = [40.0] + [10.0] * 48
    rows = _rows([(d, 40.0, c, 10.0, 10.0, 10.0) for d, c in zip(days, called, strict=True)])
    tcn = charts.bad_air(rows, "tcn", key=KEY)["bars"][0]
    assert (tcn["called"], tcn["recall"]) == (1, 1 / 49)


def test_bad_air_without_a_bad_air_day_has_no_recall() -> None:
    calm = MONTH_ROWS
    got = charts.bad_air(calm, "tcn", key=KEY)
    assert got["bad_air_days"] == 0
    assert {(b["called"], b["recall"]) for b in got["bars"]} == {(0, None)}


@pytest.mark.parametrize("build", [charts.months, charts.bad_air])
def test_the_test_year_charts_need_t27s_key(build: Any) -> None:
    with pytest.raises(
        TestPeriodError, match=r"^chart_\w+: 3 in the test period, without T27's key \(D-008\)$"
    ):
        build(MONTH_ROWS, "tcn")


@pytest.mark.parametrize("build", [charts.months, charts.bad_air])
def test_a_row_outside_2025_is_refused(build: Any) -> None:
    rows = MONTH_ROWS.copy()
    rows.loc[0, "target_day"] = date(2024, 12, 31)
    with pytest.raises(ReportableError, match=r"^chart_\w+: 1 rows outside 2025$"):
        build(rows, "tcn", key=KEY)


@pytest.mark.parametrize(
    ("build", "column"),
    [
        (charts.months, "tcn"),
        (charts.months, "persistence"),
        (charts.months, "label"),
        (charts.bad_air, "cams"),
        (charts.bad_air, "climatology"),
    ],
)
def test_a_blank_is_refused_by_column(build: Any, column: str) -> None:
    rows = MONTH_ROWS.copy()
    rows.loc[[0, 2], column] = np.nan
    with pytest.raises(ReportableError, match=rf"^chart_\w+: 2 blank values in {column}$"):
        build(rows, "tcn", key=KEY)


@pytest.mark.parametrize(
    ("build", "column"), [(charts.months, "persistence"), (charts.bad_air, "cams")]
)
def test_a_missing_column_is_refused_by_name(build: Any, column: str) -> None:
    with pytest.raises(ReportableError, match=rf"^chart_\w+: no column {column}$"):
        build(MONTH_ROWS.drop(columns=column), "tcn", key=KEY)


@pytest.mark.parametrize("build", [charts.months, charts.bad_air])
def test_the_headline_must_be_one_of_d010s_variants(build: Any) -> None:
    with pytest.raises(ReportableError, match=r"^chart_\w+: cams is not a variant$"):
        build(MONTH_ROWS, "cams", key=KEY)


def _score(
    day: str, method: str, pairs: list[tuple[float, float]], mae: float | None
) -> dict[str, Any]:
    return {
        "forecast_date": day,
        "method": method,
        "monitors": [
            {"site_id": f"s{k}", "forecast_ug_m3": f, "actual_ug_m3": a}
            for k, (f, a) in enumerate(pairs)
        ],
        "city": {"n_scored": len(pairs), "mae_ug_m3": mae, "bias_ug_m3": None},
    }


SCORES = [
    _score("2026-12-12", "tcn", [(5.0, 8.0)], 3.0),
    _score("2026-12-11", "persistence", [(10.0, 12.0), (20.0, 14.0)], 4.0),
    _score("2026-12-13", "tcn", [], None),
]


def test_live_matches_a_hand_computed_answer_in_day_order() -> None:
    got = charts.live(SCORES, as_of=date(2026, 12, 13))
    assert got == {
        "as_of": "2026-12-13",
        "days": [
            {
                "day": "2026-12-11",
                "method": "persistence",
                "monitors": 2,
                "forecast_mean": 15.0,
                "actual_mean": 13.0,
                "mae": 4.0,
            },
            {
                "day": "2026-12-12",
                "method": "tcn",
                "monitors": 1,
                "forecast_mean": 5.0,
                "actual_mean": 8.0,
                "mae": 3.0,
            },
            {
                "day": "2026-12-13",
                "method": "tcn",
                "monitors": 0,
                "forecast_mean": None,
                "actual_mean": None,
                "mae": None,
            },
        ],
    }


def test_live_refuses_a_day_past_the_snapshot() -> None:
    with pytest.raises(ReportableError, match=r"^chart_live: 2 days after 2026-12-11$"):
        charts.live(SCORES, as_of=date(2026, 12, 11))


def test_live_refuses_a_day_scored_twice() -> None:
    with pytest.raises(ReportableError, match=r"^chart_live: 2026-12-12 scored twice$"):
        charts.live([*SCORES, SCORES[0]], as_of=date(2026, 12, 13))


def test_live_needs_no_key() -> None:
    assert len(charts.live(SCORES[:1], as_of=date(2026, 12, 12))["days"]) == 1


def test_write_puts_a_declared_chart_beside_results_json(tmp_path: Path) -> None:
    data = charts.live(SCORES, as_of=date(2026, 12, 13))
    path = charts.write("chart_live.json", data, tmp_path / "results")
    assert path == tmp_path / "results" / "chart_live.json"
    assert path.read_bytes().endswith(b"}\n")
    assert json.loads(path.read_bytes()) == data
    assert path.read_bytes().decode("utf-8").startswith('{\n  "as_of"')


def test_write_makes_nested_folders_and_rewrites_in_place(tmp_path: Path) -> None:
    out = tmp_path / "a" / "b"
    first = charts.live(SCORES[:1], as_of=date(2026, 12, 12))
    charts.write("chart_live.json", first, out)
    path = charts.write("chart_live.json", charts.live(SCORES, as_of=date(2026, 12, 13)), out)
    assert len(json.loads(path.read_bytes())["days"]) == len(SCORES)


@pytest.mark.parametrize("name", ["chart_models.json", "chart_extra.json", "results.json"])
def test_write_refuses_a_name_it_does_not_own(tmp_path: Path, name: str) -> None:
    with pytest.raises(ReportableError, match=rf"^chart data: {name} is not one of charts 2 to 4$"):
        charts.write(name, {}, tmp_path)
    assert not tmp_path.joinpath(name).exists()


def test_each_declared_chart_has_one_writer(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    first = results.write(built, tmp_path / "out")[1].name
    assert (first, *charts.WRITTEN) == charts.CHARTS
