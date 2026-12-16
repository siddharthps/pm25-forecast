"""Drawing the four charts at build time (#80; D-044, D-094), on made-up data only.

Each chart draws as valid SVG with the same bytes every time, carrying its title and its alt
text as `<title>` and `<desc>` for screen readers. Null data draws a visible "Pending"
placeholder, not an error. `draw_all` reads `results/`, refuses a missing, malformed or stale
file before writing anything, and writes one SVG per declared chart into a gitignored folder.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import matplotlib
import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import chart_text, charts, draw
from tests.unit.evaluation import chart_snapshots
from tests.unit.evaluation.chart_fixtures import FILLED, PENDING, fresh, results_json

ROOT = Path(__file__).resolve().parents[3]
SVG = "{http://www.w3.org/2000/svg}"


def _texts(svg: bytes) -> str:
    """The drawn words only: every `<text>` element, never `<title>` or `<desc>`."""
    drawn = ET.fromstring(svg).iter(f"{SVG}text")  # noqa: S314
    return " ".join("".join(t.itertext()) for t in drawn)


@pytest.mark.parametrize("name", charts.CHARTS)
@pytest.mark.parametrize("table", [FILLED, PENDING], ids=["filled", "pending"])
def test_each_chart_draws_valid_svg_with_its_title_and_alt_text(
    name: str, table: dict[str, Any]
) -> None:
    data = fresh(table, name)
    root = ET.fromstring(draw.draw(name, data))  # noqa: S314
    assert root.tag == f"{SVG}svg"
    assert root.get("role") == "img"
    assert root.get("aria-labelledby") == "chart-title chart-desc"
    title, desc = root.find(f"{SVG}title"), root.find(f"{SVG}desc")
    assert title is not None and title.get("id") == "chart-title"
    assert desc is not None and desc.get("id") == "chart-desc"
    assert title.text == chart_text.SHOWN[name].title
    assert desc.text == chart_text.describe(name, data)
    assert list(root)[:2] == [title, desc]


@pytest.mark.parametrize("name", charts.CHARTS)
def test_a_chart_draws_the_same_bytes_twice(name: str) -> None:
    assert draw.draw(name, fresh(FILLED, name)) == draw.draw(name, fresh(FILLED, name))


def test_the_svg_names_no_date_or_tool_version() -> None:
    svg = draw.draw("chart_live.json", fresh(FILLED, "chart_live.json")).decode()
    assert "<dc:date>" not in svg
    assert "Matplotlib v" not in svg


@pytest.mark.parametrize("name", charts.WRITTEN)
def test_a_pending_chart_draws_the_placeholder(name: str) -> None:
    texts = _texts(draw.draw(name, fresh(PENDING, name)))
    assert "Pending" in texts
    assert f"results/{name}" in texts


@pytest.mark.parametrize("name", charts.WRITTEN)
def test_a_filled_chart_draws_no_placeholder(name: str) -> None:
    assert "Pending" not in _texts(draw.draw(name, fresh(FILLED, name)))


def test_chart_one_marks_only_its_test_bar_pending() -> None:
    pending = _texts(draw.draw("chart_models.json", fresh(PENDING, "chart_models.json")))
    filled = _texts(draw.draw("chart_models.json", fresh(FILLED, "chart_models.json")))
    assert "pending" in pending
    assert "pending" not in filled
    for label in ("Ridge", "TCN", "Persistence", "Climatology", "CAMS", "2.71", "5.40"):
        assert label in pending
        assert label in filled
    assert "2.50" in filled


def test_charts_show_short_names_and_values_to_two_decimals() -> None:
    months = _texts(draw.draw("chart_months.json", fresh(FILLED, "chart_months.json")))
    assert "TCN" in months and "Persistence" in months
    assert "tcn" not in months.split()
    bad_air = _texts(draw.draw("chart_bad_air.json", fresh(FILLED, "chart_bad_air.json")))
    assert "67%" in bad_air and "12 of 18" in bad_air
    live = _texts(draw.draw("chart_live.json", fresh(FILLED, "chart_live.json")))
    assert "Persistence launch" in live


def test_months_draws_the_monitor_days_under_each_month() -> None:
    texts = _texts(draw.draw("chart_months.json", fresh(FILLED, "chart_months.json")))
    assert texts.count("300") == 11
    assert "Feb" in texts


def test_bad_air_without_a_bad_air_day_draws_a_note() -> None:
    data = fresh(FILLED, "chart_bad_air.json")
    data["bad_air_days"] = 0
    for bar in data["bars"]:
        bar.update(called=0, recall=None)
    assert "No bad-air monitor-day" in _texts(draw.draw("chart_bad_air.json", data))


def test_draw_refuses_an_undeclared_chart() -> None:
    with pytest.raises(ReportableError, match=r"^chart_maps\.json is not a declared chart$"):
        draw.draw("chart_maps.json", {})


def _results_dir(tmp_path: Path, table: dict[str, Any], *, test: bool, live: bool) -> Path:
    results = tmp_path / "results"
    results.mkdir()
    (results / "results.json").write_text(json.dumps(results_json(test=test, live=live)), "utf-8")
    for name in charts.CHARTS:
        (results / name).write_text(json.dumps(fresh(table, name)), "utf-8")
    return results


@pytest.mark.parametrize(
    ("table", "done"), [(FILLED, True), (PENDING, False)], ids=["filled", "pending"]
)
def test_draw_all_writes_one_svg_per_declared_chart(
    tmp_path: Path, table: dict[str, Any], done: bool
) -> None:
    results = _results_dir(tmp_path, table, test=done, live=done)
    out = tmp_path / "docs" / "charts"
    paths = draw.draw_all(results, out)
    assert [p.name for p in paths] == [chart_text.svg_name(n) for n in charts.CHARTS]
    for name, path in zip(charts.CHARTS, paths, strict=True):
        assert path.parent == out
        assert path.read_bytes() == draw.draw(name, fresh(table, name))


def test_draw_all_replaces_an_old_drawing(tmp_path: Path) -> None:
    results = _results_dir(tmp_path, PENDING, test=False, live=False)
    out = tmp_path / "charts"
    out.mkdir()
    (out / "chart_live.svg").write_text("old", "utf-8")
    draw.draw_all(results, out)
    assert (out / "chart_live.svg").read_bytes() == draw.draw(
        "chart_live.json", fresh(PENDING, "chart_live.json")
    )


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (
            lambda r: (r / "chart_live.json").unlink(),
            "chart_live.json: no data file in results/ (D-094)",
        ),
        (
            lambda r: (r / "chart_months.json").write_text('{"year": 2025}', "utf-8"),
            "chart_months.json: schema refused at the top level",
        ),
        (
            lambda r: (r / "results.json").write_text(
                json.dumps(results_json(test=True, live=False)), "utf-8"
            ),
            "chart_models.json is pending, but results.json's headline.test_mae is filled",
        ),
    ],
)
def test_draw_all_refuses_before_writing_anything(tmp_path: Path, spoil: Any, message: str) -> None:
    results = _results_dir(tmp_path, PENDING, test=False, live=False)
    spoil(results)
    out = tmp_path / "charts"
    with pytest.raises(ReportableError) as caught:
        draw.draw_all(results, out)
    assert str(caught.value) == message
    assert not out.exists()


def test_main_draws_from_results_into_docs_charts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _results_dir(tmp_path, PENDING, test=False, live=False)
    monkeypatch.chdir(tmp_path)
    assert draw.main([]) == 0
    assert sorted(p.name for p in (tmp_path / "docs" / "charts").iterdir()) == sorted(
        chart_text.svg_name(n) for n in charts.CHARTS
    )
    assert capsys.readouterr().out == "drew 4 charts into docs/charts\n"


def test_main_reports_a_refusal_by_its_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (_results_dir(tmp_path, PENDING, test=False, live=False) / "chart_live.json").unlink()
    monkeypatch.chdir(tmp_path)
    assert draw.main([]) == 1
    assert capsys.readouterr().err == "chart_live.json: no data file in results/ (D-094)\n"


def test_the_drawn_folder_is_gitignored() -> None:
    git = shutil.which("git")
    assert git is not None
    probe = subprocess.run(
        [git, "check-ignore", "--quiet", "--no-index", "docs/charts/chart_models.svg"],
        cwd=ROOT,
        check=False,
    )
    assert probe.returncode == 0
    assert Path("docs/charts") == draw.OUT_DIR


def test_a_day_missing_from_the_live_scores_draws_as_a_gap() -> None:
    data = fresh(FILLED, "chart_live.json")
    data["days"] = [data["days"][0], {**data["days"][0], "day": "2026-12-11"}]
    texts = _texts(draw.draw("chart_live.json", data))
    assert "Dec 10" in texts
    assert texts.count("Persistence launch") == 2


def test_the_snapshots_were_made_with_the_locked_matplotlib() -> None:
    made_with = chart_snapshots.stored_version()
    assert made_with == matplotlib.__version__, (
        f"chart snapshots made with matplotlib {made_with}, running {matplotlib.__version__}: "
        "refresh with python -m tests.unit.evaluation.chart_snapshots --update, then look at "
        "the charts"
    )


@pytest.mark.parametrize("key", chart_snapshots.keys())
def test_each_chart_matches_its_snapshot(key: str) -> None:
    assert chart_snapshots.checksum(key) == chart_snapshots.stored_charts()[key], (
        f"{key} looks different: if intended, refresh with "
        "python -m tests.unit.evaluation.chart_snapshots --update, then look at the charts"
    )


def test_every_fixture_chart_has_a_snapshot_and_no_other() -> None:
    assert sorted(chart_snapshots.stored_charts()) == sorted(chart_snapshots.keys())


def test_a_live_record_with_no_scored_day_draws_a_note() -> None:
    data = {
        "as_of": "2026-12-10",
        "days": [
            {
                "day": "2026-12-10",
                "method": "tcn",
                "monitors": 0,
                "forecast_mean": None,
                "actual_mean": None,
                "mae": None,
            }
        ],
    }
    assert "No day scored up to 2026-12-10." in _texts(draw.draw("chart_live.json", data))


def _days(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"day": day, "method": method} for day, method in pairs]


def test_runs_joins_consecutive_days_and_splits_at_a_gap_or_another_method() -> None:
    days = _days(
        ("2026-12-01", "persistence"),
        ("2026-12-02", "persistence"),
        ("2026-12-03", "persistence"),
        ("2026-12-04", "tcn"),
        ("2026-12-05", "persistence"),
        ("2026-12-07", "persistence"),
        ("2026-12-08", "persistence"),
    )
    assert draw._runs(days, "persistence") == [(0, 2), (4, 4), (6, 7)]
    assert draw._runs(days, "tcn") == [(3, 3)]
    assert draw._runs(days, "lstm") == []


def test_accessible_refuses_output_without_an_svg_element() -> None:
    with pytest.raises(ReportableError, match=r"^the drawn chart has no svg element$"):
        draw._accessible("<html></html>", "t", "a")


def test_main_takes_the_results_and_out_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    results = _results_dir(tmp_path, PENDING, test=False, live=False)
    out = tmp_path / "elsewhere"
    assert draw.main(["--results-dir", str(results), "--out", str(out)]) == 0
    assert len(list(out.glob("*.svg"))) == len(charts.CHARTS)
    assert capsys.readouterr().out == f"drew 4 charts into {out.as_posix()}\n"


def test_a_long_live_track_labels_every_few_days_not_every_day() -> None:
    """#350: about a dozen date labels at most fit the chart; 12 days get every second day."""
    data = fresh(FILLED, "chart_live.json")
    first = data["days"][0]
    data["days"] = [{**first, "day": f"2026-12-{d:02d}"} for d in range(1, 13)]
    data["as_of"] = "2026-12-12"
    texts = _texts(draw.draw("chart_live.json", data))
    labels = re.findall(r"Dec \d\d", texts)
    assert labels == ["Dec 01", "Dec 03", "Dec 05", "Dec 07", "Dec 09", "Dec 11"]
