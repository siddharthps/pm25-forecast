"""The development-period feature table (#21, T15; D-008, D-062).

`airwatch.features.history` loads 2009-2024 AQS and ERA5 from the bucket, builds one row per
(monitor, target day), checks the table's shape and counts its blanks. moto stands in for S3.
The rules: no 2025 part is ever read, the inputs stop at the end of the development period, a
missing part stops the run, and a table of the wrong shape is refused with the reason.
"""

import io
import json
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import boto3
import pandas as pd
import pytest
from moto import mock_aws

from airwatch.features import history
from airwatch.features.build import FEATURE_COLUMNS, KEY_COLUMNS, build_features
from airwatch.observations.aqs_bulk import MANIFEST_KEY
from airwatch.observations.aqs_bulk import Part as AqsPart
from airwatch.observations.schema import concat_hourly
from airwatch.storage import S3Store
from airwatch.weather.bulk import Part as WeatherPart
from airwatch.weather.openmeteo import Source
from tests.unit.features.helpers import PHOENIX, SITE_A, SITE_B, SITES, pm_day, weather_day

BUCKET = "test-private-bucket"
SHARED_BUCKET = "test-shared-read-only-bucket"
LAST = history.DEV_LAST
DAYS = [LAST - timedelta(days=2), LAST - timedelta(days=1), LAST]


class RecordingStore(S3Store):
    """An S3Store that remembers every key it was asked for."""

    def __init__(self, store: S3Store) -> None:
        super().__init__(store._s3, store._bucket)
        self.read: list[str] = []

    def get(self, key: str) -> bytes | None:
        self.read.append(key)
        return super().get(key)


@pytest.fixture
def store() -> Iterator[S3Store]:
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        yield S3Store(s3, BUCKET)


def _put(store: S3Store, key: str, df: pd.DataFrame) -> None:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine="pyarrow")
    store.put(key, buf.getvalue())


def _seed(store: S3Store, *, with_2025: bool = True) -> None:
    """Both sites: AQS for Dec 2024 (and Jan 2025), ERA5 for the last days of 2024."""
    manifest: dict[str, dict[str, int]] = {}
    for site in SITES:
        dec = concat_hourly(
            pm_day(LAST - timedelta(days=k), [k + h / 10 for h in range(24)], site=site)
            for k in range(1, 9)
        )
        part = AqsPart(site, 2024)
        _put(store, part.key, dec)
        manifest[part.key] = {"rows": len(dec)}
        if with_2025:
            jan = pm_day(date(2025, 1, 1), 99.0, site=site)
            later = AqsPart(site, 2025)
            _put(store, later.key, jan)
            manifest[later.key] = {"rows": len(jan)}
        wx = pd.concat([weather_day(d, site=site) for d in DAYS], ignore_index=True)
        wx = wx.drop_duplicates("valid_utc")
        _put(store, WeatherPart(Source.ERA5, site, 2024).key, wx)
    store.put(MANIFEST_KEY, json.dumps({"version": 1, "parts": manifest}).encode())


@pytest.fixture(scope="module")
def seeded() -> Iterator[S3Store]:
    """One seeded bucket for the tests that only read it; the others get their own."""
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=SHARED_BUCKET)
        bucket = S3Store(s3, SHARED_BUCKET)
        _seed(bucket)
        yield bucket


@pytest.fixture(scope="module")
def built(seeded: S3Store) -> pd.DataFrame:
    pm, wx = history.load_inputs(seeded, SITES, PHOENIX, years=range(2024, 2025))
    return build_features(pm, wx, DAYS, sites=SITES, tz=PHOENIX)


def test_the_development_period_is_d008s() -> None:
    assert (date(2009, 1, 1), date(2024, 12, 31)) == (history.DEV_FIRST, history.DEV_LAST)
    days = history.dev_days()
    assert (days[0], days[-1], len(days)) == (history.DEV_FIRST, history.DEV_LAST, 5844)


def test_no_2025_part_is_ever_read(seeded: S3Store) -> None:
    recording = RecordingStore(seeded)
    pm, wx = history.load_inputs(recording, SITES, PHOENIX, years=range(2024, 2025))
    assert recording.read, "the loader read nothing"
    assert not [k for k in recording.read if "year=2025" in k or "year=2026" in k]
    assert pm["time_utc"].max() < history.dev_end_utc(PHOENIX)
    assert wx["valid_utc"].max() <= history.dev_end_utc(PHOENIX)


def test_rows_after_the_period_inside_a_2024_part_are_dropped(store: S3Store) -> None:
    _seed(store, with_2025=False)
    stray = pm_day(date(2025, 1, 1), 99.0, site=SITE_A)
    part = AqsPart(SITE_A, 2024)
    raw = store.get(part.key)
    assert raw is not None
    salted = concat_hourly([pd.read_parquet(io.BytesIO(raw)), stray])
    _put(store, part.key, salted)
    manifest = json.loads(store.get(MANIFEST_KEY) or b"{}")
    manifest["parts"][part.key] = {"rows": len(salted)}
    store.put(MANIFEST_KEY, json.dumps(manifest).encode())
    pm, _ = history.load_inputs(store, SITES, PHOENIX, years=range(2024, 2025))
    assert len(pm) == len(salted) - len(stray) + 8 * 24
    assert pm["time_utc"].max() < history.dev_end_utc(PHOENIX)


def test_weather_after_the_period_inside_a_2024_part_is_dropped(store: S3Store) -> None:
    _seed(store)
    key = WeatherPart(Source.ERA5, SITE_A, 2024).key
    raw = store.get(key)
    assert raw is not None
    wx = pd.read_parquet(io.BytesIO(raw))
    stray = wx.tail(1).assign(valid_utc=history.dev_end_utc(PHOENIX) + timedelta(hours=1))
    _put(store, key, pd.concat([wx, stray], ignore_index=True))
    _, loaded = history.load_inputs(store, SITES, PHOENIX, years=range(2024, 2025))
    assert loaded["valid_utc"].max() == history.dev_end_utc(PHOENIX)


def test_a_missing_weather_part_stops_the_run(store: S3Store) -> None:
    _seed(store)
    store._s3.delete_object(Bucket=BUCKET, Key=WeatherPart(Source.ERA5, SITE_B, 2024).key)
    with pytest.raises(history.MissingPartError, match=r"site=040131003/year=2024"):
        history.load_inputs(store, SITES, PHOENIX, years=range(2024, 2025))


def test_a_well_formed_table_passes_the_shape_check(built: pd.DataFrame) -> None:
    history.check_table(built, SITES, DAYS)


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (lambda t: t.iloc[1:], r"^5 rows, expected 6 \(2 monitors x 3 days\)$"),
        (lambda t: pd.concat([t, t.iloc[:1]]), r"^1 duplicate \(monitor, target day\) rows$"),
        (
            lambda t: pd.concat([t, t.iloc[:1].assign(temp_mean=-1.0)]),
            r"^1 duplicate \(monitor, target day\) rows$",
        ),
        (
            lambda t: t.assign(target_day=t["target_day"].replace({LAST: LAST + timedelta(1)})),
            r"^2 target days outside 2009-01-01 to 2024-12-31$",
        ),
        (lambda t: t.drop(columns=["temp_mean"]), r"^columns differ from D-062's$"),
    ],
    ids=["missing-row", "duplicate-row", "duplicate-key", "day-outside", "columns"],
)
def test_a_misshapen_table_is_refused_with_its_reason(
    built: pd.DataFrame, damage: object, reason: str
) -> None:
    table = damage(built.copy())  # type: ignore[operator]
    with pytest.raises(history.TableShapeError, match=reason):
        history.check_table(table, SITES, DAYS)


def test_the_summary_counts_blanks_per_feature_and_by_monitor_year(built: pd.DataFrame) -> None:
    table = built.copy()
    assert table[list(FEATURE_COLUMNS)].notna().all().all(), "the seed has every feature"
    table.loc[table["site_id"] == SITE_B, "pm_mean_d1"] = float("nan")
    table.loc[0, "temp_mean"] = float("nan")
    s = history.summarise(table)
    assert s["rows"] == 6
    assert s["monitors"] == 2
    assert s["first_day"] == "2024-12-29" and s["last_day"] == "2024-12-31"
    assert s["blank_cells"]["pm_mean_d1"] == 3
    assert s["blank_cells"]["temp_mean"] == 1
    assert set(s["blank_cells"]) == set(FEATURE_COLUMNS)
    assert s["complete_rows"] == 2
    assert s["pm_mean_d1_blank_by_monitor_year"] == {SITE_A: {"2024": 0}, SITE_B: {"2024": 3}}


def test_the_markdown_report_reads_exactly() -> None:
    summary = {
        "rows": 6,
        "monitors": 2,
        "first_day": "2024-12-29",
        "last_day": "2024-12-31",
        "complete_rows": 2,
        "blank_cells": {"pm_mean_d1": 3, "temp_mean": 1},
    }
    assert history.render_markdown(summary) == (
        "# Development-period feature table\n"
        "\n"
        "6 rows: 2 monitors, 2024-12-29 to 2024-12-31. 2 rows have every feature.\n"
        "\n"
        "| Feature | Blank rows |\n"
        "| --- | ---: |\n"
        "| pm_mean_d1 | 3 |\n"
        "| temp_mean | 1 |\n"
    )


def test_a_run_saves_the_table_and_a_counts_only_report(
    seeded: S3Store, built: pd.DataFrame, tmp_path: Path
) -> None:
    """Twice into nested folders: a rerun overwrites, and the table is the Phoenix-day build."""
    out, reports = tmp_path / "a" / "features", tmp_path / "b" / "reports"
    for _ in range(2):
        summary = history.run(
            seeded, SITES, PHOENIX, DAYS, out_dir=out, report_dir=reports, years=range(2024, 2025)
        )
    table = pd.read_parquet(out / history.TABLE_NAME)
    assert list(table.columns) == [*KEY_COLUMNS, *FEATURE_COLUMNS]
    assert isinstance(table.index, pd.RangeIndex), "no stored index"
    pd.testing.assert_frame_equal(table, built)
    assert summary == history.summarise(built)
    assert json.loads((reports / "features.json").read_text(encoding="utf-8")) == summary
    assert (reports / "features.md").read_text(encoding="utf-8") == history.render_markdown(summary)
