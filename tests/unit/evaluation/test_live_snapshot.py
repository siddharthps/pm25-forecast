"""The live snapshot (#366; D-044, D-045, D-092, D-097, D-114), on made-up scores.

- The headline model is scored only on the days its record names it, from its first record to the
  as-of date; a day issued by anything else is left out and named, a day without a record is an
  empty calendar day, and a record without a score refuses.
- All three comparisons and the model's MAE use one common set of monitor-days (`track`'s rule),
  so each baseline's MAE minus the model's is the gap; the interval is D-045's bootstrap.
- The persistence launch period, before the model's first day, pools every monitor-day its
  scores hold.
- A day past the as-of date, a day scored twice, a score without its record or with another
  method are refused. The loader reads only days up to the as-of date.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import charts, live_snapshot, results
from airwatch.evaluation.bootstrap import mae_gap_interval
from airwatch.forecast.record import encode, record_key, score_key
from airwatch.weather.cams_save import cams_key
from tests.unit.evaluation.test_results import make_reports
from tests.unit.forecast.fakes import MemoryStore
from tests.unit.forecast.test_track import TABLE, A, B, Days, day, steady

LAUNCH, MODEL = 3, 5
AS_OF = date.fromisoformat(day(LAUNCH + MODEL - 1))


@pytest.fixture(autouse=True)
def _own_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The default `data/reports/` and `results/` resolve inside this test's folder: a write
    to a default path can't leak into the project or into a later test (#366's mutation run)."""
    monkeypatch.chdir(tmp_path)


def window(launch: int = LAUNCH, model: int = MODEL) -> Days:
    """`launch` persistence days, then `model` TCN days, each with A's steady values: issued 12,
    persistence 13, CAMS 15, climatology 10, against an actual of 10."""
    days = steady(Days(), launch, method="persistence")
    return steady(days, model, start=launch, method="tcn")


def built(days: Days, as_of: date = AS_OF) -> dict[str, Any]:
    return live_snapshot.build(
        days.scores, days.records, days.cams, TABLE, as_of=as_of, headline="tcn"
    )


def drop(days: Days, d: str) -> Days:
    days.scores = [s for s in days.scores if s["forecast_date"] != d]
    days.records.pop(d)
    days.cams.pop(d, None)
    return days


def test_a_steady_window_matches_a_hand_computed_answer() -> None:
    got = built(window())
    assert got["as_of"] == AS_OF.isoformat()
    assert got["headline"] == "tcn"
    assert got["model"] == {"first_day": day(LAUNCH), "days_scored": MODEL, "mae": 2.0}
    assert got["launch_period"] == {"first_day": day(0), "days_scored": LAUNCH, "mae": 2.0}
    assert got["common_monitor_days"] == MODEL
    vs = got["model_vs"]
    assert {b: (vs[b]["mae"], vs[b]["gap"]) for b in vs} == {
        "persistence": (3.0, 1.0),
        "climatology": (0.0, -2.0),
        "cams": (5.0, 3.0),
    }
    assert {b: vs[b]["verdict"] for b in vs} == {
        "persistence": "better",
        "climatology": "worse",
        "cams": "better",
    }
    assert (got["left_out"], got["empty_days"]) == ([], [])


def test_launch_days_never_move_the_models_numbers() -> None:
    calm = built(window())
    stormy = window()
    for k in range(LAUNCH):
        d = day(k)
        stormy.records[d]["forecasts"][0]["forecast_ug_m3"] = 90.0
        stormy.scores[k]["monitors"][0]["forecast_ug_m3"] = 90.0
    got = built(stormy)
    assert (got["model"], got["model_vs"]) == (calm["model"], calm["model_vs"])
    assert got["launch_period"]["mae"] == 80.0


def test_one_common_set_for_every_comparison_and_the_models_mae() -> None:
    days = window()
    d = day(LAUNCH + 1)
    days.records[d]["forecasts"].append({"site_id": B, "forecast_ug_m3": 30.0})
    days.scores[LAUNCH + 1]["monitors"].append(
        {"site_id": B, "forecast_ug_m3": 30.0, "actual_ug_m3": 10.0, "error_ug_m3": 20.0}
    )
    days.cams[d]["monitors"][B] = {"mean_ug_m3": 15.0}
    got = built(days)
    assert got["model"]["mae"] == 2.0
    assert got["common_monitor_days"] == MODEL
    for name, mae in (("persistence", 3.0), ("climatology", 0.0), ("cams", 5.0)):
        assert got["model_vs"][name]["mae"] == mae
        assert got["model_vs"][name]["gap"] == pytest.approx(mae - got["model"]["mae"])


def test_the_launch_period_pools_every_monitor_day_its_scores_hold() -> None:
    days = window()
    for k in range(LAUNCH):
        days.cams.pop(day(k))
    days.records[day(0)]["forecasts"].append({"site_id": B, "forecast_ug_m3": 30.0})
    days.scores[0]["monitors"].append(
        {"site_id": B, "forecast_ug_m3": 30.0, "actual_ug_m3": 10.0, "error_ug_m3": 20.0}
    )
    got = built(days)
    assert got["launch_period"] == {
        "first_day": day(0),
        "days_scored": LAUNCH,
        "mae": (20.0 + 2.0 * LAUNCH) / (LAUNCH + 1),
    }


def test_each_interval_is_d045s_on_the_common_monitor_days() -> None:
    days = steady(Days(), 1, method="persistence")
    actuals = [10.0, 14.0, 9.0, 17.0, 11.0, 8.0, 13.0, 16.0, 10.0, 12.0]
    for k, actual in enumerate(actuals, start=1):
        days.add(
            day(k),
            issued={A: 12.0},
            actual={A: actual},
            kept={A: 13.0},
            cams_means={A: 15.0},
        )
    got = built(days, as_of=date.fromisoformat(day(len(actuals))))
    dates = [date.fromisoformat(day(k)) for k in range(1, len(actuals) + 1)]
    model = [abs(12.0 - a) for a in actuals]
    for name, value in (("persistence", 13.0), ("climatology", 10.0), ("cams", 15.0)):
        want = mae_gap_interval(dates, [abs(value - a) for a in actuals], model)
        vs = got["model_vs"][name]
        assert (vs["gap"], vs["ci_low"], vs["ci_high"], vs["verdict"]) == (
            want.gap,
            want.low,
            want.high,
            want.verdict,
        )


def test_a_fallback_day_inside_the_window_is_left_out_and_named() -> None:
    days = window()
    d = day(LAUNCH + 2)
    days.records[d]["method"] = "persistence"
    days.scores[LAUNCH + 2]["method"] = "persistence"
    days.scores[LAUNCH + 2]["monitors"][0]["forecast_ug_m3"] = 90.0
    got = built(days)
    assert got["left_out"] == [{"day": d, "method": "persistence"}]
    assert got["model"] == {"first_day": day(LAUNCH), "days_scored": MODEL - 1, "mae": 2.0}
    assert got["common_monitor_days"] == MODEL - 1
    assert got["launch_period"]["days_scored"] == LAUNCH


def test_a_day_issued_by_another_model_before_the_first_is_left_out_too() -> None:
    days = window()
    days.records[day(1)]["method"] = "lstm"
    days.scores[1]["method"] = "lstm"
    got = built(days)
    assert got["left_out"] == [{"day": day(1), "method": "lstm"}]
    assert got["launch_period"]["days_scored"] == LAUNCH - 1


def test_a_day_without_a_record_is_an_empty_calendar_day() -> None:
    days = drop(window(), day(LAUNCH + 2))
    got = built(days)
    assert got["empty_days"] == [day(LAUNCH + 2)]
    assert got["model"]["days_scored"] == MODEL - 1
    model_days = [k for k in range(LAUNCH, LAUNCH + MODEL) if k != LAUNCH + 2]
    dates = [date.fromisoformat(day(k)) for k in model_days]
    want = mae_gap_interval(dates, [3.0] * len(dates), [2.0] * len(dates))
    assert got["model_vs"]["persistence"]["ci_low"] == want.low


def test_a_missing_record_on_the_snapshot_day_is_an_empty_day_too() -> None:
    days = drop(window(model=MODEL + 1), day(LAUNCH + MODEL))
    got = built(days, as_of=date.fromisoformat(day(LAUNCH + MODEL)))
    assert got["empty_days"] == [day(LAUNCH + MODEL)]
    assert got["model"]["days_scored"] == MODEL


def test_days_scored_counts_only_days_with_a_common_monitor_day() -> None:
    days = window()
    days.cams.pop(day(LAUNCH + 1))
    got = built(days)
    assert got["model"]["days_scored"] == MODEL - 1
    assert got["common_monitor_days"] == MODEL - 1
    assert got["empty_days"] == []


@pytest.mark.parametrize("k", [LAUNCH + MODEL - 1, 1])
def test_a_record_without_a_score_refuses_naming_the_day(k: int) -> None:
    days = window()
    days.scores = [s for s in days.scores if s["forecast_date"] != day(k)]
    with pytest.raises(
        ReportableError, match=rf"^live snapshot: no score yet for {day(k)} \(D-114\)$"
    ):
        built(days)


def test_every_unscored_record_is_named_oldest_first() -> None:
    days = window()
    gone = {day(LAUNCH + 4), day(LAUNCH + 1)}
    days.scores = [s for s in days.scores if s["forecast_date"] not in gone]
    with pytest.raises(
        ReportableError,
        match=rf"^live snapshot: no score yet for {day(LAUNCH + 1)}, {day(LAUNCH + 4)} \(D-114\)$",
    ):
        built(days)


def test_a_score_past_the_snapshot_is_refused() -> None:
    days = steady(window(), 2, start=LAUNCH + MODEL)
    with pytest.raises(ReportableError, match=rf"^live snapshot: 2 days after {AS_OF}$"):
        built(days)


def test_a_record_past_the_snapshot_is_refused() -> None:
    days = window()
    late = day(LAUNCH + MODEL)
    days.records[late] = dict(days.records[day(LAUNCH)], forecast_date=late)
    with pytest.raises(ReportableError, match=rf"^live snapshot: 1 days after {AS_OF}$"):
        built(days)


def test_a_day_scored_twice_is_refused() -> None:
    days = window()
    days.scores.append(days.scores[LAUNCH])
    with pytest.raises(ReportableError, match=rf"^live snapshot: {day(LAUNCH)} scored twice$"):
        built(days)


def test_a_score_without_its_record_is_refused() -> None:
    days = window()
    days.records.pop(day(LAUNCH + 1))
    with pytest.raises(
        ReportableError, match=rf"^live snapshot: {day(LAUNCH + 1)} has a score but no record$"
    ):
        built(days)


def test_a_score_naming_another_method_than_its_record_is_refused() -> None:
    days = window()
    days.scores[LAUNCH + 1]["method"] = "persistence"
    with pytest.raises(
        ReportableError,
        match=rf"^live snapshot: {day(LAUNCH + 1)}'s score says persistence, its record tcn$",
    ):
        built(days)


def test_a_score_before_233_naming_no_method_reads_as_persistence() -> None:
    days = window()
    for k in range(LAUNCH):
        del days.scores[k]["method"]
    assert built(days)["launch_period"]["days_scored"] == LAUNCH


def test_no_record_by_the_headline_is_refused() -> None:
    with pytest.raises(
        ReportableError, match=rf"^live snapshot: no record issued by tcn up to {AS_OF}$"
    ):
        built(window(launch=LAUNCH + MODEL, model=0))


def test_no_common_monitor_day_on_the_models_days_is_refused() -> None:
    days = window()
    for k in range(LAUNCH, LAUNCH + MODEL):
        days.cams.pop(day(k))
    with pytest.raises(
        ReportableError, match=r"^live snapshot: no common monitor-day on tcn's days \(D-114\)$"
    ):
        built(days)


def test_no_launch_period_is_refused() -> None:
    with pytest.raises(
        ReportableError, match=rf"^live snapshot: no launch period before {day(0)}$"
    ):
        built(window(launch=0, model=MODEL), as_of=date.fromisoformat(day(MODEL - 1)))


def test_a_launch_period_without_a_scored_monitor_day_is_refused() -> None:
    days = window()
    for k in range(LAUNCH):
        days.scores[k]["monitors"] = []
    with pytest.raises(
        ReportableError, match=r"^live snapshot: the launch period has no scored monitor-day$"
    ):
        built(days)


def test_the_order_of_the_scores_changes_nothing() -> None:
    days = window()
    shuffled = window()
    shuffled.scores.reverse()
    assert built(shuffled) == built(days)


def private_store(days: Days) -> MemoryStore:
    store = MemoryStore()
    for d, r in days.records.items():
        store.put(record_key(date.fromisoformat(d)), encode(r))
        store.put(f"records/forecast_date={d}/features.parquet", b"\x84 not json")
    for s in days.scores:
        store.put(score_key(date.fromisoformat(s["forecast_date"])), json.dumps(s).encode())
    for d, c in days.cams.items():
        store.put(cams_key(date.fromisoformat(d)), json.dumps(c).encode())
    return store


def test_load_reads_only_the_days_up_to_the_snapshot() -> None:
    days = window()
    later = steady(window(), 3, start=LAUNCH + MODEL)
    later.records[day(LAUNCH + MODEL + 3)] = dict(
        later.records[day(LAUNCH)], forecast_date=day(LAUNCH + MODEL + 3)
    )
    loaded = live_snapshot.load(private_store(later), AS_OF)
    assert loaded == (
        sorted(days.scores, key=lambda s: str(s["forecast_date"])),
        days.records,
        days.cams,
    )


def test_save_report_makes_its_folders_and_reuses_an_empty_one(tmp_path: Path) -> None:
    fresh = tmp_path / "nowhere" / "reports"
    path = live_snapshot.save_report({"as_of": "2026-12-23"}, fresh)
    assert path == fresh / results.LIVE_REPORT
    assert json.loads(path.read_bytes()) == {"as_of": "2026-12-23"}
    empty = tmp_path / "empty"
    (empty / "live").mkdir(parents=True)
    assert live_snapshot.save_report({"as_of": "2026-12-23"}, empty).is_file()


def setup_results(tmp_path: Path) -> tuple[Path, Path]:
    reports = make_reports(tmp_path / "reports")
    out = tmp_path / "results"
    results.write(results.build(reports), out)
    return reports, out


def snapshot(store: MemoryStore, reports: Path, out: Path) -> list[Path]:
    return live_snapshot.run(
        store, as_of=AS_OF, headline="tcn", table=TABLE, reports_dir=reports, results_dir=out
    )


def test_run_writes_the_report_chart_3_and_the_live_keys(tmp_path: Path) -> None:
    days = window()
    reports, out = setup_results(tmp_path)
    before = json.loads((out / "results.json").read_bytes())
    paths = snapshot(private_store(days), reports, out)
    report_path = reports / results.LIVE_REPORT
    assert paths == [report_path, out / "chart_live.json", out / "results.json"]
    assert json.loads(report_path.read_bytes()) == built(days)
    chart = json.loads((out / "chart_live.json").read_bytes())
    assert chart == charts.live(days.scores, as_of=AS_OF)
    after = json.loads((out / "results.json").read_bytes())
    assert after["live"] == results.live_section(built(days))
    assert after["live"]["model_vs"]["persistence"]["verdict"] == "better"
    assert {k: v for k, v in after.items() if k not in ("live", "sources")} == {
        k: v for k, v in before.items() if k not in ("live", "sources")
    }
    assert set(after["sources"]) - set(before["sources"]) == {results.LIVE_REPORT}


def test_a_second_run_on_the_same_inputs_changes_no_byte(tmp_path: Path) -> None:
    store = private_store(window())
    reports, out = setup_results(tmp_path)
    paths = snapshot(store, reports, out)
    first = [p.read_bytes() for p in paths]
    assert snapshot(store, reports, out) == paths
    assert [p.read_bytes() for p in paths] == first


def test_a_run_whose_report_differs_from_the_one_kept_is_refused_and_writes_nothing(
    tmp_path: Path,
) -> None:
    reports, out = setup_results(tmp_path)
    snapshot(private_store(window()), reports, out)
    kept = {p: p.read_bytes() for p in (reports / results.LIVE_REPORT, out / "results.json")}
    (out / "chart_live.json").unlink()
    changed = window()
    changed.scores[LAUNCH]["monitors"][0]["actual_ug_m3"] = 11.0
    with pytest.raises(
        ReportableError,
        match=r"^live snapshot: live/snapshot\.json exists and differs; the snapshot runs once "
        r"\(D-114\)$",
    ):
        snapshot(private_store(changed), reports, out)
    assert {p: p.read_bytes() for p in kept} == kept
    assert not (out / "chart_live.json").exists()


def test_a_refused_snapshot_writes_nothing(tmp_path: Path) -> None:
    days = window()
    days.scores.pop()
    reports, out = setup_results(tmp_path)
    before = (out / "results.json").read_bytes()
    with pytest.raises(ReportableError, match=r"no score yet"):
        snapshot(private_store(days), reports, out)
    assert not (reports / results.LIVE_REPORT).exists()
    assert not (out / "chart_live.json").exists()
    assert (out / "results.json").read_bytes() == before
