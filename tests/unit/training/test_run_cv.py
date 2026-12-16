"""The baseline CV run (#22, T16; D-008, D-009, D-065), on moto.

`airwatch.training.run_cv` joins the feature table to the AQS labels and CAMS's daily means from
the bucket, runs the main table (persistence, climatology) and the CAMS table (all three, on
rows with a CAMS mean), and saves a report. No 2025 part is ever read, and a missing CAMS part
stops the run.
"""

import io
import json
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import boto3
import numpy as np
import pandas as pd
import pytest
from moto import mock_aws

from airwatch.features.history import MissingPartError
from airwatch.observations.aqs_bulk import MANIFEST_KEY
from airwatch.observations.aqs_bulk import Part as AqsPart
from airwatch.observations.schema import concat_hourly
from airwatch.storage import S3Store
from airwatch.timeutil import local_day_window_utc
from airwatch.training import run_cv
from airwatch.weather import cams
from airwatch.weather.bulk import Part as WeatherPart
from airwatch.weather.cams import CamsSource
from tests.unit.features.helpers import PHOENIX, SITE_A, SITE_B, SITES, pm_day

BUCKET = "test-cv-bucket"
SHARED_BUCKET = "test-cv-shared-read-only-bucket"
DAYS_2018 = [date(2018, 12, 20) + timedelta(days=k) for k in range(12)]
DAYS_2024 = [date(2024, 12, 20) + timedelta(days=k) for k in range(12)]
LEVEL = {SITE_A: 10.0, SITE_B: 20.0}
CAMS_LEVEL = {SITE_A: 13.0, SITE_B: 18.0}


class RecordingStore(S3Store):
    def __init__(self, store: S3Store) -> None:
        super().__init__(store._s3, store._bucket)
        self.read: list[str] = []

    def get(self, key: str) -> bytes | None:
        self.read.append(key)
        return super().get(key)


def _put(store: S3Store, key: str, df: pd.DataFrame) -> None:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine="pyarrow")
    store.put(key, buf.getvalue())


def _cams_rows(site: str, days: list[date], level: float) -> pd.DataFrame:
    start, _ = local_day_window_utc(days[0], PHOENIX)
    _, end = local_day_window_utc(days[-1], PHOENIX)
    hours = pd.date_range(start, end, freq="h", inclusive="left")
    return pd.DataFrame(
        {
            "site_id": site,
            "valid_utc": hours,
            cams.VARIABLE: level,
            "source": CamsSource.HISTORY.value,
            "run_start_utc": hours,
            "available_at_utc": hours,
        }
    )


def _alternating_by_utc_date(rows: pd.DataFrame) -> pd.DataFrame:
    """12 on even UTC dates, 36 on odd ones: a day's mean depends on whose midnights bound it."""
    level = np.where(rows["valid_utc"].dt.day % 2 == 0, 12.0, 36.0)
    return rows.assign(**{cams.VARIABLE: level})


def _seed(store: S3Store, *, cams_2024: bool = True, alternating_cams: bool = False) -> None:
    manifest: dict[str, dict[str, int]] = {}
    for site in SITES:
        for year, days in ((2018, DAYS_2018), (2024, DAYS_2024)):
            pm = concat_hourly(pm_day(d, LEVEL[site], site=site) for d in days if d.year == year)
            if year == 2024:
                pm = concat_hourly([pm, pm_day(date(2025, 1, 1), 999.0, site=site, hours=1)])
            part = AqsPart(site, year)
            _put(store, part.key, pm)
            manifest[part.key] = {"rows": len(pm)}
        late = pm_day(date(2025, 1, 1), 999.0, site=site)
        part = AqsPart(site, 2025)
        _put(store, part.key, late)
        manifest[part.key] = {"rows": len(late)}
        for year in (2022, 2023, 2024, 2025):
            if year == 2024 and not cams_2024:
                continue
            days = DAYS_2024 if year >= 2024 else [date(year, 6, 1)]
            level = 999.0 if year == 2025 else CAMS_LEVEL[site]
            rows = _cams_rows(site, days, level)
            rows = rows[rows["valid_utc"].dt.year == year]
            if alternating_cams and year == 2024:
                rows = _alternating_by_utc_date(rows)
            _put(store, WeatherPart(CamsSource.HISTORY, site, year).key, rows)
    store.put(MANIFEST_KEY, json.dumps({"version": 1, "parts": manifest}).encode())


def _features() -> pd.DataFrame:
    """D-1 means: 1 below the level, so persistence is 1 off on every row."""
    rows = [
        {"site_id": s, "target_day": d, "pm_mean_d1": LEVEL[s] - 1.0}
        for s in SITES
        for d in [date(2018, 12, 19), *DAYS_2018, *DAYS_2024]
    ]
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def seeded() -> Iterator[S3Store]:
    """One seeded bucket for the tests that only read it; the missing-part test has its own."""
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=SHARED_BUCKET)
        bucket = S3Store(s3, SHARED_BUCKET)
        _seed(bucket)
        yield bucket


@pytest.fixture
def store(seeded: S3Store) -> RecordingStore:
    return RecordingStore(seeded)


def test_a_run_scores_both_tables_and_saves_the_report(
    store: RecordingStore, tmp_path: Path
) -> None:
    out = tmp_path / "cv" / "nested"
    summary = run_cv.run(store, SITES, PHOENIX, _features(), report_dir=out)
    main, with_cams = summary["main"], summary["cams"]
    assert [r["fold"] for r in main["folds"]] == [2024, 2024]
    assert main["means"]["persistence"]["mae"] == 1.0
    assert main["means"]["climatology"]["mae"] == 0.0
    assert with_cams["means"]["cams"]["mae"] == 2.5
    assert set(with_cams["means"]) == {"persistence", "climatology", "cams"}
    assert summary["rows"] == {
        "table": 50,
        "labelled": 48,
        "exam": 24,
        "exam_with_cams": 22,
    }
    assert json.loads((out / "baselines.json").read_text("utf-8")) == summary
    assert (out / "baselines.md").read_text("utf-8") == run_cv.render_markdown(summary)


def test_no_2025_part_is_ever_read(store: RecordingStore, tmp_path: Path) -> None:
    run_cv.run(store, SITES, PHOENIX, _features(), report_dir=tmp_path)
    assert store.read
    assert not [k for k in store.read if "year=2025" in k]


def test_the_last_day_has_no_cams_mean_since_its_hours_run_into_2025(store: RecordingStore) -> None:
    means = run_cv.load_cams(store, SITES, PHOENIX)
    last = means[means["target_day"] == date(2024, 12, 31)]
    assert last.empty
    assert means["cams_mean"].notna().all()
    assert set(means["cams_mean"]) == set(CAMS_LEVEL.values())


def test_labels_stop_at_the_end_of_the_period(store: RecordingStore) -> None:
    """The 2024 part holds the first hour of 2025 (local); it is cut, and 31 Dec keeps 24 hours.

    Killed mutmut survivors (#22): a cut at or after local midnight, or one in another zone.
    """
    labels = run_cv.load_labels(store, PHOENIX)
    assert labels["target_day"].max() == date(2024, 12, 31)
    assert 999.0 not in set(labels["label"])
    assert labels[labels["target_day"] == date(2024, 12, 31)]["n_hours"].tolist() == [24, 24]


def test_a_missing_cams_part_stops_the_run(tmp_path: Path) -> None:
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        bucket = S3Store(s3, BUCKET)
        _seed(bucket, cams_2024=False)
        with pytest.raises(MissingPartError, match=r"^cams part missing: .*year=2024"):
            run_cv.run(bucket, SITES, PHOENIX, _features(), report_dir=tmp_path)
    assert not list(tmp_path.iterdir())


def test_cams_daily_means_follow_the_citys_days(tmp_path: Path) -> None:
    """Killed mutmut survivor (#316): `run` gives `load_cams` the city's zone.

    CAMS is 12 on even UTC dates and 36 on odd ones. A Phoenix day runs 07:00 to 07:00 UTC, so
    it holds 17 hours of its own UTC date and 7 of the next: 19 on even days (20 to 30 Dec, 6
    of them), 29 on odd ones (21 to 29 Dec, 5). 31 Dec has no mean (its last 7 hours are in
    2025). Against labels of 10 and 20: (6 x 9 + 5 x 19) + (6 x 1 + 5 x 9) = 200 over 22 rows.
    UTC days would score 302 / 22, Chicago's 20 rows another figure.
    """
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        bucket = S3Store(s3, BUCKET)
        _seed(bucket, alternating_cams=True)
        summary = run_cv.run(bucket, SITES, PHOENIX, _features(), report_dir=tmp_path)
    assert summary["rows"]["exam_with_cams"] == 22
    assert summary["cams"]["means"]["cams"]["mae"] == pytest.approx(200 / 22)


def test_an_infinite_value_is_refused_not_written_as_infinity() -> None:
    """Killed mutmut survivors (#316): `_clean` blanks NaN but leaves infinity, so only
    `allow_nan=False` keeps the report strict JSON (no `Infinity` token)."""
    with pytest.raises(ValueError, match=r"^Out of range float values are not JSON compliant"):
        run_cv.to_json({"means": {"skill": np.float64(-np.inf)}})


def test_a_2025_feature_row_is_refused(store: RecordingStore, tmp_path: Path) -> None:
    features = pd.concat(
        [
            _features(),
            pd.DataFrame([{"site_id": SITE_A, "target_day": date(2025, 1, 1), "pm_mean_d1": 1.0}]),
        ]
    )
    with pytest.raises(run_cv.TestYearError, match=r"^outside_dev_period:"):
        run_cv.run(store, SITES, PHOENIX, features, report_dir=tmp_path)


def test_blanks_become_null_in_the_json() -> None:
    summary = {"x": float("nan"), "y": [np.float64(1.5)], "z": {"w": np.int64(2)}}
    assert (
        run_cv.to_json(summary) == '{\n "x": null,\n "y": [\n  1.5\n ],\n "z": {\n  "w": 2\n }\n}\n'
    )


def test_the_markdown_report_reads_exactly() -> None:
    means = {
        "persistence": {
            "mae": 1.0,
            "rmse": 1.25,
            "skill": 0.0,
            "usg_recall": None,
            "folds": 1,
            "n": 4,
        },
        "cams": {
            "mae": 2.0,
            "rmse": 2.5,
            "skill": -1.0,
            "usg_recall": 0.25,
            "folds": 1,
            "n": 4,
        },
    }
    summary = {
        "rows": {"table": 8, "labelled": 6, "exam": 4, "exam_with_cams": 2},
        "main": {
            "folds": [{"fold": 2024, "forecast": "persistence", "n": 4, "mae": 1.0}],
            "means": means,
        },
        "cams": {"folds": [], "means": {}},
    }
    assert run_cv.render_markdown(summary) == "\n".join(
        [
            "# Baselines in cross-validation (2019-2024)",
            "",
            "8 rows; 6 with a label; 4 exam rows (label and D-1 mean); 2 also with a CAMS mean.",
            "",
            "## Main table",
            "",
            "| Forecast | Folds | Rows | MAE | RMSE | Skill | USG recall |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            "| persistence | 1 | 4 | 1.000 | 1.250 | 0.000 | - |",
            "| cams | 1 | 4 | 2.000 | 2.500 | -1.000 | 0.250 |",
            "",
            "## CAMS table (rows with a CAMS mean)",
            "",
            "| Forecast | Folds | Rows | MAE | RMSE | Skill | USG recall |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            "",
        ]
    )
