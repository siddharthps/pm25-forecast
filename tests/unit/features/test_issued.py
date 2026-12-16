"""A year's inputs as the forecasts were issued (#33; D-007, D-008, D-091, D-106, D-112), on moto.

The test year's features are built by the same code as T22's GFS table (`history.load_inputs`
and `build_features`), so on 2024 they equal it: the proof's part (b). A 28-day lead-in gives
January's longest windows their days. Every loader refuses a part or a day after 2024 without
T27's key, before it reads anything, and the labels refuse an hour after 2025 even with it.
"""

from __future__ import annotations

from datetime import date, timedelta
from itertools import pairwise
from typing import Any

import pandas as pd
import pytest

from airwatch.evaluation.guard import TestPeriodError, TestRead
from airwatch.features import history, issued
from airwatch.features.issued import LEAD_IN_DAYS, feature_days, issued_features, year_inputs
from airwatch.observations.schema import concat_hourly
from airwatch.storage import S3Store
from airwatch.training import labels as labels_module
from airwatch.training import run_cv
from airwatch.training.split import TestYearError
from airwatch.training.tuning import LSTM_GRID, TCN_GRID
from airwatch.weather.bulk import Part as WeatherPart
from airwatch.weather.cams import CamsSource
from airwatch.weather.openmeteo import Source
from tests.unit.features.helpers import PHOENIX, SITES, pm_day
from tests.unit.features.test_history import (
    DAYS,
    RecordingStore,
    _build,
    _seed,
    _seed_gfs,
    store,  # noqa: F401  (the moto bucket fixture)
)
from tests.unit.training.test_run_cv import _cams_rows, _put


def test_the_lead_in_covers_the_longest_window() -> None:
    longest = max(int(s["window"]) for s in [*LSTM_GRID, *TCN_GRID])
    assert LEAD_IN_DAYS == longest == 28


def test_the_feature_days_run_from_the_lead_in_to_the_years_end() -> None:
    days = feature_days(2025)
    assert (days[0], days[-1], len(days)) == (date(2024, 12, 4), date(2025, 12, 31), 365 + 28)
    assert all(b - a == timedelta(days=1) for a, b in pairwise(days))


def test_on_2024_the_issued_path_equals_the_gfs_table(store: S3Store) -> None:  # noqa: F811
    _seed(store)
    _seed_gfs(store)
    got = issued_features(store, SITES, PHOENIX, DAYS, years=range(2024, 2025))
    pd.testing.assert_frame_equal(got, _build(store, Source.GFS_ARCHIVE))


def test_the_shape_check_takes_its_own_period(store: S3Store) -> None:  # noqa: F811
    _seed(store)
    _seed_gfs(store)
    table = _build(store, Source.GFS_ARCHIVE)
    history.check_table(table, SITES, DAYS, period=(DAYS[0], DAYS[-1]))
    with pytest.raises(
        history.TableShapeError, match=rf"^2 target days outside {DAYS[1]} to {DAYS[-1]}$"
    ):
        history.check_table(table, SITES, DAYS, period=(DAYS[1], DAYS[-1]))


@pytest.mark.parametrize(
    ("years", "last_day", "count"),
    [(range(2024, 2026), history.DEV_LAST, 1), (range(2024, 2025), date(2025, 1, 3), 3)],
)
def test_load_inputs_refuses_the_test_period_without_the_key_reading_nothing(
    store: S3Store,  # noqa: F811
    years: range,
    last_day: date,
    count: int,
) -> None:
    recording = RecordingStore(store)
    with pytest.raises(TestPeriodError, match=rf"^load_inputs: {count} in the test period,"):
        history.load_inputs(
            recording, SITES, PHOENIX, years=years, weather=Source.GFS_ARCHIVE, last_day=last_day
        )
    assert recording.read == []


def test_load_inputs_with_the_key_cuts_at_the_last_days_end(store: S3Store) -> None:  # noqa: F811
    _seed(store)
    _seed_gfs(store)
    for site in SITES:
        part = WeatherPart(Source.GFS_ARCHIVE, site, 2024).key
        store.put(WeatherPart(Source.GFS_ARCHIVE, site, 2025).key, store.get(part) or b"")
    pm, _ = history.load_inputs(
        store,
        SITES,
        PHOENIX,
        years=range(2024, 2026),
        weather=Source.GFS_ARCHIVE,
        last_day=date(2025, 1, 1),
        key=TestRead(),
    )
    local = pm["time_utc"].dt.tz_convert(PHOENIX).dt.date
    assert local.max() == date(2025, 1, 1)


def test_load_labels_refuses_a_2025_part_without_the_key(store: S3Store) -> None:  # noqa: F811
    recording = RecordingStore(store)
    with pytest.raises(TestPeriodError, match=r"^load_labels: 1 in the test period,"):
        run_cv.load_labels(recording, PHOENIX, years=range(2025, 2026))
    assert recording.read == []


def test_load_labels_with_the_key_gives_the_years_labels(store: S3Store) -> None:  # noqa: F811
    _seed(store)
    got = run_cv.load_labels(
        store, PHOENIX, years=range(2025, 2026), last_day=date(2025, 12, 31), key=TestRead()
    )
    assert sorted(got["target_day"].unique()) == [date(2025, 1, 1)]
    assert (got["label"] == 99.0).all()


@pytest.mark.parametrize(
    ("years", "days", "count"),
    [
        (range(2024, 2026), (date(2024, 12, 1), history.DEV_LAST), 1),
        (range(2024, 2025), (date(2024, 12, 1), date(2025, 1, 2)), 2),
    ],
)
def test_load_cams_refuses_the_test_period_without_the_key_reading_nothing(
    store: S3Store,  # noqa: F811
    years: range,
    days: tuple[date, date],
    count: int,
) -> None:
    recording = RecordingStore(store)
    with pytest.raises(TestPeriodError, match=rf"^load_cams: {count} in the test period,"):
        run_cv.load_cams(recording, SITES, PHOENIX, years=years, days=days)
    assert recording.read == []


def test_labels_refuse_a_test_year_hour_without_the_key() -> None:
    hourly = concat_hourly([pm_day(date(2025, 3, 1), 5.0, site=SITES[0])])
    with pytest.raises(TestYearError, match=r"^outside_dev_period: 24 target day"):
        labels_module.labels(hourly, PHOENIX)
    with pytest.raises(TestPeriodError, match=r"^labels: 24 in the test period,"):
        labels_module.labels(hourly, PHOENIX, key=object())  # type: ignore[arg-type]
    assert labels_module.labels(hourly, PHOENIX, key=TestRead())["label"].tolist() == [5.0]


def test_labels_refuse_an_hour_after_the_test_year_even_with_the_key() -> None:
    hourly = concat_hourly([pm_day(date(2026, 1, 1), 5.0, site=SITES[0])])
    with pytest.raises(TestYearError, match=r"^after_test_year: 24 hour\(s\) after 2025-12-31$"):
        labels_module.labels(hourly, PHOENIX, key=TestRead())


def test_year_inputs_asks_each_loader_for_the_year_and_passes_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, dict[str, Any]] = {}
    key = TestRead()

    bucket = object()
    features = pd.DataFrame({"target_day": [date(2025, 1, 1)]})
    cams = pd.DataFrame({"target_day": [date(2025, 1, 1)]})

    def fake_features(*args: Any, **kwargs: Any) -> pd.DataFrame:
        assert args[:3] == (bucket, SITES, PHOENIX)
        calls["features"] = {"days": args[3], **kwargs}
        return features

    def fake_labels(*args: Any, **kwargs: Any) -> pd.DataFrame:
        assert args == (bucket, PHOENIX)
        calls["labels"] = kwargs
        return pd.DataFrame(
            {"site_id": [SITES[0]] * 2, "target_day": [date(2024, 12, 31), date(2025, 1, 1)]}
        )

    def fake_cams(*args: Any, **kwargs: Any) -> pd.DataFrame:
        assert args == (bucket, SITES, PHOENIX)
        calls["cams"] = kwargs
        return cams

    monkeypatch.setattr(issued, "issued_features", fake_features)
    monkeypatch.setattr(issued, "load_labels", fake_labels)
    monkeypatch.setattr(issued, "load_cams", fake_cams)
    got = year_inputs(bucket, SITES, PHOENIX, 2025, key=key)  # type: ignore[arg-type]
    assert got.features is features
    assert got.cams is cams
    assert calls["features"] == {"days": feature_days(2025), "years": range(2024, 2027), "key": key}
    assert calls["labels"] == {
        "years": range(2025, 2026),
        "last_day": date(2025, 12, 31),
        "key": key,
    }
    assert calls["cams"] == {
        "years": range(2025, 2027),
        "days": (date(2025, 1, 1), date(2025, 12, 31)),
        "key": key,
    }
    assert got.labels["target_day"].tolist() == [date(2025, 1, 1)]


def test_issued_features_hands_the_key_the_last_day_and_the_period_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}
    bucket, key, table = object(), TestRead(), pd.DataFrame({"x": [1]})
    days = feature_days(2025)

    def fake_inputs(*args: Any, **kwargs: Any) -> tuple[str, str]:
        calls["inputs"] = (args, kwargs)
        return "pm", "wx"

    def fake_build(*args: Any, **kwargs: Any) -> pd.DataFrame:
        calls["build"] = (args, kwargs)
        return table

    def fake_check(*args: Any, **kwargs: Any) -> None:
        calls["check"] = (args, kwargs)

    monkeypatch.setattr(issued, "load_inputs", fake_inputs)
    monkeypatch.setattr(issued, "build_features", fake_build)
    monkeypatch.setattr(issued, "check_table", fake_check)
    got = issued_features(bucket, SITES, PHOENIX, days, years=range(2024, 2027), key=key)  # type: ignore[arg-type]
    assert got is table
    assert calls["inputs"] == (
        (bucket, SITES, PHOENIX),
        {
            "years": range(2024, 2027),
            "weather": Source.GFS_ARCHIVE,
            "last_day": date(2025, 12, 31),
            "key": key,
        },
    )
    assert calls["build"] == (("pm", "wx", days), {"sites": SITES, "tz": PHOENIX})
    assert calls["check"] == ((table, SITES, days), {"period": (days[0], date(2025, 12, 31))})


def test_the_years_last_day_gets_its_cams_mean_from_the_next_years_part(
    store: S3Store,  # noqa: F811
) -> None:
    """Phoenix's 31 December ends at 07:00 UTC on 1 January: the next UTC year's part holds it."""
    site = SITES[0]
    rows = _cams_rows(site, [date(2025, 12, 30), date(2026, 1, 1)], 7.0)
    for year in (2025, 2026):
        part = rows[rows["valid_utc"].dt.year == year]
        _put(store, WeatherPart(CamsSource.HISTORY, site, year).key, part)
    days = (date(2025, 12, 30), date(2025, 12, 31))
    both = run_cv.load_cams(
        store, [site], PHOENIX, years=range(2025, 2027), days=days, key=TestRead()
    )
    assert both["target_day"].tolist() == [date(2025, 12, 30), date(2025, 12, 31)]
    assert both["cams_mean"].tolist() == [7.0, 7.0]
    one = run_cv.load_cams(
        store, [site], PHOENIX, years=range(2025, 2026), days=days, key=TestRead()
    )
    assert one["target_day"].tolist() == [date(2025, 12, 30)]


def test_the_periods_edge_days_keep_their_labels() -> None:
    """The first dev day without a key; with one, the last dev day counts nothing in the test
    period, and the test year's last day is not after it."""
    first = concat_hourly([pm_day(date(2009, 1, 1), 4.0, site=SITES[0])])
    assert labels_module.labels(first, PHOENIX)["label"].tolist() == [4.0]
    dev_end = concat_hourly([pm_day(date(2024, 12, 31), 5.0, site=SITES[0])])
    got = labels_module.labels(dev_end, PHOENIX, key=object())  # type: ignore[arg-type]
    assert got["label"].tolist() == [5.0]
    test_end = concat_hourly([pm_day(date(2025, 12, 31), 6.0, site=SITES[0])])
    assert labels_module.labels(test_end, PHOENIX, key=TestRead())["label"].tolist() == [6.0]
