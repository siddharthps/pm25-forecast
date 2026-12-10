"""The four charts' words and rules, apart from the drawing (#80; D-044, D-092, D-094).

On made-up data only (`chart_fixtures`). Each declared chart has one page and one title; its
data file fits a schema; a chart is pending exactly when its `results.json` leaf is still null,
and either half filled alone is refused; the alt text reproduces a hand-written answer; the
pending files come from code and never overwrite a written result.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import chart_text, charts, names, results
from airwatch.evaluation.guard import TestRead
from tests.unit.evaluation import test_charts
from tests.unit.evaluation.chart_fixtures import FILLED, PENDING, fresh, results_json
from tests.unit.evaluation.test_results import make_reports

ROOT = Path(__file__).resolve().parents[3]
NAMES = charts.CHARTS


def test_each_declared_chart_has_one_page_and_title() -> None:
    assert tuple(chart_text.SHOWN) == charts.CHARTS
    assert {n: s.page for n, s in chart_text.SHOWN.items()} == {
        "chart_models.json": "models.md",
        "chart_months.json": "models.md",
        "chart_live.json": "live.md",
        "chart_bad_air.json": "models.md",
    }
    titles = [s.title for s in chart_text.SHOWN.values()]
    assert len(set(titles)) == len(titles)
    for title in titles:
        assert title.startswith("How ")
        assert not any(ch.isdigit() for ch in title)


@pytest.mark.parametrize(
    ("name", "svg"),
    [("chart_models.json", "chart_models.svg"), ("chart_live.json", "chart_live.svg")],
)
def test_svg_name_swaps_the_extension(name: str, svg: str) -> None:
    assert chart_text.svg_name(name) == svg


def test_svg_name_refuses_an_undeclared_chart() -> None:
    with pytest.raises(ReportableError, match=r"^chart_maps\.json is not a declared chart$"):
        chart_text.svg_name("chart_maps.json")


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("table", [FILLED, PENDING], ids=["filled", "pending"])
def test_both_shapes_of_each_chart_fit_its_schema(name: str, table: dict[str, Any]) -> None:
    chart_text.check(name, fresh(table, name))


@pytest.mark.parametrize(
    ("name", "spoil", "where"),
    [
        ("chart_models.json", lambda d: d["panels"][0].pop("test"), "panels/0"),
        ("chart_months.json", lambda d: d["months"].pop(), "months"),
        ("chart_months.json", lambda d: d["months"][0].update(rows=-1), "months/0/rows"),
        ("chart_bad_air.json", lambda d: d.update(extra=1), "the top level"),
        ("chart_bad_air.json", lambda d: d["bars"][0].update(recall=1.5), "bars/0/recall"),
        ("chart_live.json", lambda d: d["days"][0].update(method="gru"), "days/0/method"),
        ("chart_live.json", lambda d: d["days"][0].update(day="9 Dec"), "days/0/day"),
    ],
)
def test_the_schema_refuses_a_bad_file_saying_where(name: str, spoil: Any, where: str) -> None:
    data = fresh(FILLED, name)
    spoil(data)
    with pytest.raises(ReportableError) as caught:
        chart_text.check(name, data)
    assert str(caught.value) == f"{name}: schema refused at {where}"


@pytest.mark.parametrize("name", NAMES)
def test_pending_is_told_from_filled(name: str) -> None:
    assert chart_text.is_pending(name, fresh(PENDING, name)) is True
    assert chart_text.is_pending(name, fresh(FILLED, name)) is False


def test_an_empty_month_is_a_gap_not_pending() -> None:
    data = fresh(FILLED, "chart_months.json")
    assert data["months"][1]["rows"] == 0
    assert chart_text.is_pending("chart_months.json", data) is False


@pytest.mark.parametrize(
    ("name", "half"),
    [
        ("chart_models.json", lambda d: d["panels"][0]["test"].update(forecaster=None)),
        ("chart_models.json", lambda d: d["panels"][0]["test"].update(mae=None)),
        ("chart_months.json", lambda d: d["months"][5].update(rows=None)),
        ("chart_bad_air.json", lambda d: d.update(bad_air_days=None)),
        ("chart_bad_air.json", lambda d: d["bars"][2].update(called=None)),
        ("chart_live.json", lambda d: d.update(as_of=None)),
        ("chart_live.json", lambda d: d.update(days=[])),
    ],
)
def test_a_half_filled_chart_is_refused(name: str, half: Any) -> None:
    data = fresh(FILLED, name)
    half(data)
    with pytest.raises(ReportableError, match=rf"^{name}: part pending, part filled$"):
        chart_text.is_pending(name, data)


@pytest.mark.parametrize(
    ("name", "leaf"),
    [
        ("chart_models.json", "headline.test_mae"),
        ("chart_months.json", "headline.test_mae"),
        ("chart_bad_air.json", "headline.test_mae"),
        ("chart_live.json", "live.as_of"),
    ],
)
def test_a_chart_agrees_with_its_results_leaf(name: str, leaf: str) -> None:
    test, live = leaf == "headline.test_mae", leaf == "live.as_of"
    filled_results = results_json(test=test, live=live)
    null_results = results_json(test=False, live=False)
    chart_text.agree(name, fresh(FILLED, name), filled_results)
    chart_text.agree(name, fresh(PENDING, name), null_results)
    with pytest.raises(ReportableError) as stale:
        chart_text.agree(name, fresh(PENDING, name), filled_results)
    assert str(stale.value) == f"{name} is pending, but results.json's {leaf} is filled"
    with pytest.raises(ReportableError) as early:
        chart_text.agree(name, fresh(FILLED, name), null_results)
    assert str(early.value) == f"{name} holds a result, but results.json's {leaf} is null"


def test_the_other_leaf_does_not_count() -> None:
    chart_text.agree(
        "chart_live.json", fresh(PENDING, "chart_live.json"), results_json(test=True, live=False)
    )
    chart_text.agree(
        "chart_months.json",
        fresh(PENDING, "chart_months.json"),
        results_json(test=False, live=True),
    )


MODELS_ALT = (
    "How each model's error compares with the baselines. Mean absolute error in µg/m³, lower is "
    "better. Cross-validation, 2019 to 2024: Ridge 2.71, TCN 2.31, Persistence 3.46, "
    "Climatology 3.20. Cross-validation on the rows with a CAMS forecast, 2022 to 2024: "
    "Ridge 2.80, TCN 2.30, CAMS 5.40. Test year 2025, TCN: 2.50."
)
MONTHS_START = (
    "How the error changes month by month over the test year. Mean absolute error in µg/m³ "
    "in 2025, with the monitor-days scored. January: TCN 2.10, Persistence 3.10, "
    "300 monitor-days. February: no monitor-days. March: TCN 2.30, Persistence 3.30, "
    "300 monitor-days. "
)
BAD_AIR_ALT = (
    "How many bad-air days each forecaster saw coming. 18 monitor-days in 2025 were rated "
    "Unhealthy for Sensitive Groups or worse (AQI 101 and above). The share each forecaster "
    "called: TCN 67% (12), Persistence 50% (9), Climatology 0% (0), CAMS 22% (4)."
)
LIVE_ALT = (
    "How the live forecast tracked what happened. City means in µg/m³ of the forecast and of "
    "the measured value, each day to 2026-12-24. 2026-12-09, Persistence: forecast 8.00, "
    "measured 9.25, mean error 1.50 over 10 monitors. 2026-12-10, TCN: forecast 7.13, "
    "measured 7.00, mean error 0.88 over 9 monitors. 2026-12-11, TCN: not scored."
)


def test_the_alt_text_of_each_filled_chart_matches_a_hand_written_answer() -> None:
    assert (
        chart_text.describe("chart_models.json", fresh(FILLED, "chart_models.json")) == MODELS_ALT
    )
    months = chart_text.describe("chart_months.json", fresh(FILLED, "chart_months.json"))
    assert months.startswith(MONTHS_START)
    assert months.endswith("December: TCN 3.20, Persistence 4.20, 300 monitor-days.")
    assert months.count("monitor-days") == 13
    assert (
        chart_text.describe("chart_bad_air.json", fresh(FILLED, "chart_bad_air.json"))
        == BAD_AIR_ALT
    )
    assert chart_text.describe("chart_live.json", fresh(FILLED, "chart_live.json")) == LIVE_ALT


def test_bad_air_without_a_bad_air_day_says_so() -> None:
    data = fresh(FILLED, "chart_bad_air.json")
    data["bad_air_days"] = 0
    for bar in data["bars"]:
        bar.update(called=0, recall=None)
    assert chart_text.describe("chart_bad_air.json", data) == (
        "How many bad-air days each forecaster saw coming. No monitor-day in 2025 was rated "
        "Unhealthy for Sensitive Groups or worse (AQI 101 and above), so there is no share to "
        "show."
    )


@pytest.mark.parametrize(
    ("name", "tail"),
    [
        ("chart_months.json", "Pending until T27's single test read."),
        ("chart_bad_air.json", "Pending until T27's single test read."),
        ("chart_live.json", "Pending until the live snapshot at the end of T29's window."),
    ],
)
def test_a_pending_chart_says_what_will_fill_it(name: str, tail: str) -> None:
    title = chart_text.SHOWN[name].title
    assert chart_text.describe(name, fresh(PENDING, name)) == f"{title}. {tail}"


def test_chart_one_pending_keeps_the_cv_bars_and_marks_the_test_bar() -> None:
    alt = chart_text.describe("chart_models.json", fresh(PENDING, "chart_models.json"))
    assert alt == MODELS_ALT.replace(
        "Test year 2025, TCN: 2.50.", "Test year 2025: pending until T27's single test read."
    )


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("table", [FILLED, PENDING], ids=["filled", "pending"])
def test_alt_text_is_one_line_and_safe_in_a_markdown_image(
    name: str, table: dict[str, Any]
) -> None:
    alt = chart_text.describe(name, fresh(table, name))
    assert not set(alt) & set("[]\n\r<>`*_")
    assert alt.startswith(chart_text.SHOWN[name].title + ". ")


def test_alt_text_shows_names_never_code_keys() -> None:
    for name in NAMES:
        alt = chart_text.describe(name, fresh(FILLED, name))
        for key in ("tcn", "ridge", "persistence", "climatology", "cams"):
            assert f" {key} " not in f" {alt} ".replace(",", " ").replace(":", " ")


def test_desc_element_escapes_markup() -> None:
    assert (
        chart_text.desc_element("a < b & c > d")
        == '<desc id="chart-desc">a &lt; b &amp; c &gt; d</desc>'
    )


@pytest.mark.parametrize("name", charts.WRITTEN)
def test_charts_pending_builds_the_pending_shape(name: str) -> None:
    assert charts.pending(name, "tcn") == fresh(PENDING, name)


def test_charts_pending_refuses_chart_one_and_a_non_variant() -> None:
    with pytest.raises(
        ReportableError, match=r"^chart data: chart_models\.json is not one of charts 2 to 4$"
    ):
        charts.pending("chart_models.json", "tcn")
    with pytest.raises(ReportableError, match=r"^chart data: cams is not a variant$"):
        charts.pending("chart_months.json", "cams")


def test_write_pending_writes_only_the_missing_files(tmp_path: Path) -> None:
    kept = charts.write("chart_months.json", fresh(FILLED, "chart_months.json"), tmp_path)
    before = kept.read_bytes()
    written = charts.write_pending("tcn", tmp_path)
    assert sorted(p.name for p in written) == ["chart_bad_air.json", "chart_live.json"]
    assert kept.read_bytes() == before
    assert json.loads((tmp_path / "chart_live.json").read_text("utf-8")) == fresh(
        PENDING, "chart_live.json"
    )
    assert charts.write_pending("tcn", tmp_path) == []


def test_write_refuses_a_file_outside_its_schema(tmp_path: Path) -> None:
    data = fresh(FILLED, "chart_live.json")
    data["days"][0]["monitors"] = -1
    with pytest.raises(
        ReportableError, match=r"^chart_live\.json: schema refused at days/0/monitors$"
    ):
        charts.write("chart_live.json", data, tmp_path)
    assert not (tmp_path / "chart_live.json").exists()


def test_the_real_builders_output_fits_the_schema() -> None:
    key = TestRead()
    chart_text.check("chart_months.json", charts.months(test_charts.MONTH_ROWS, "tcn", key=key))
    chart_text.check("chart_bad_air.json", charts.bad_air(test_charts.BAD_AIR_ROWS, "tcn", key=key))


def test_the_repository_holds_every_declared_chart_agreeing_with_results_json() -> None:
    results = json.loads((ROOT / "results" / "results.json").read_text("utf-8"))
    for name in NAMES:
        path = ROOT / "results" / name
        assert path.is_file(), f"{name} has no data file in results/"
        data = json.loads(path.read_text("utf-8"))
        chart_text.check(name, data)
        chart_text.agree(name, data, results)


def test_the_schemas_name_lists_are_names_pys() -> None:
    defs = charts.schema()["$defs"]
    assert defs["forecaster"]["enum"] == list(names.NAMES)
    live_day = defs["chart_live.json"]["properties"]["days"]["items"]["properties"]
    assert set(live_day["method"]["enum"]) == set(names.DESCRIPTIONS)


def test_results_write_refuses_a_chart_one_outside_its_schema(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    built.chart["panels"][0]["bars"][0]["kind"] = "champion"
    with pytest.raises(
        ReportableError, match=r"^chart_models\.json: schema refused at panels/0/bars/0/kind$"
    ):
        results.write(built, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def _results_dir(tmp_path: Path, headline: str) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "results.json").write_text(json.dumps({"headline": {"model": headline}}), "utf-8")
    return tmp_path


def test_pending_command_writes_the_missing_files_for_the_headline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _results_dir(tmp_path, "lstm")
    assert charts.main(["--pending", "--results-dir", str(out)]) == 0
    assert capsys.readouterr().out == "wrote 3 pending chart files\n"
    months = json.loads((out / "chart_months.json").read_text("utf-8"))
    assert months["forecasters"] == ["lstm", "persistence"]
    assert charts.main(["--pending", "--results-dir", str(out)]) == 0
    assert capsys.readouterr().out == "wrote 0 pending chart files\n"


def test_pending_command_reports_a_refusal_by_its_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _results_dir(tmp_path, "cams")
    assert charts.main(["--pending", "--results-dir", str(out)]) == 1
    assert capsys.readouterr().err == "chart data: cams is not a variant\n"
    assert sorted(p.name for p in out.iterdir()) == ["results.json"]


def test_the_charts_command_does_nothing_without_pending() -> None:
    with pytest.raises(SystemExit) as caught:
        charts.main([])
    assert caught.value.code == 2


@pytest.mark.parametrize("check", [chart_text.is_pending, chart_text.describe, chart_text.check])
def test_an_undeclared_chart_is_refused_by_name(check: Any) -> None:
    with pytest.raises(ReportableError, match=r"^chart_maps\.json is not a declared chart$"):
        check("chart_maps.json", {})


def test_a_day_not_scored_mid_record_keeps_the_days_after_it() -> None:
    data = fresh(FILLED, "chart_live.json")
    data["days"] = [data["days"][2], *data["days"][:2]]
    data["days"][0]["day"] = "2026-12-08"
    alt = chart_text.describe("chart_live.json", data)
    assert "2026-12-08, TCN: not scored. 2026-12-09, Persistence: forecast 8.00" in alt
    assert alt.endswith("mean error 0.88 over 9 monitors.")


def test_pending_command_reads_results_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _results_dir(tmp_path / "results", "tcn")
    monkeypatch.chdir(tmp_path)
    assert charts.main(["--pending"]) == 0
    assert capsys.readouterr().out == "wrote 3 pending chart files\n"
    assert (tmp_path / "results" / "chart_live.json").is_file()
