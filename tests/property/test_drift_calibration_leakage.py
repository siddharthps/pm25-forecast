"""The drift calibration never reads the test year (#232, D-008, D-086), on generated data.

Changing or deleting any row dated after 2024-12-31, in either input table, leaves every
threshold and every measured rate unchanged. The generated periods reach into 2025 on purpose:
the real ones stop at 2024-12-29, where no 2025 row is in reach anyway, so only windows ending
in 2025 test the date cut itself.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from airwatch.monitoring import drift
from airwatch.monitoring import drift_calibrate as cal
from tests.unit.monitoring.test_drift_calibrate import fake_distance

PERIODS = cal.Periods(
    era5_calibration=(date(2023, 6, 4), date(2023, 7, 2)),
    era5_holdout=(date(2024, 12, 29), date(2025, 1, 26)),
    gfs_calibration=(date(2024, 7, 7), date(2024, 7, 21)),
    gfs_holdout=(date(2024, 12, 29), date(2025, 2, 23)),
)


def _table(seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    first, last = date(2022, 1, 1), date(2025, 2, 28)
    rows = []
    for i in range((last - first).days + 1):
        row: dict[str, object] = {c: float(rng.normal(10, 2)) for c in drift.DRIFT_NUMERIC}
        rows.append(row | {"site_id": "a", "target_day": first + timedelta(days=i), "monitor": "a"})
    return pd.DataFrame(rows)


Inputs = tuple[pd.DataFrame, pd.DataFrame, dict[str, object]]


@pytest.fixture
def inputs() -> Inputs:
    """Both tables and their calibration, built when a test runs, not when every test worker
    collects this file; no test changes them."""
    dev, gfs = _table(1), _table(2)
    return dev, gfs, cal.calibrate(dev, gfs, fake_distance, PERIODS)


def test_the_generated_periods_reach_past_the_cut(inputs: Inputs) -> None:
    skipped = inputs[2]["skipped"]
    assert isinstance(skipped, dict)
    assert skipped["gfs_holdout"] > 0
    assert skipped["era5_holdout"] > 0


def _late(table: pd.DataFrame) -> pd.Series:
    return pd.Series([d > date(2024, 12, 31) for d in table["target_day"]], index=table.index)


@settings(
    max_examples=8,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(st.floats(-1e3, 1e3, allow_nan=False), st.booleans(), st.booleans())
def test_rows_after_2024_never_change_the_calibration(
    inputs: Inputs, shift: float, drop: bool, gfs: bool
) -> None:
    """The fixture is read-only, so sharing it across examples is safe."""
    dev_in, gfs_in, base = inputs
    target = (gfs_in if gfs else dev_in).copy()
    late = _late(target)
    if drop:
        target = target[~late]
    else:
        target.loc[late, list(drift.DRIFT_NUMERIC)] += shift
    dev, gfs_table = (dev_in, target) if gfs else (target, gfs_in)
    assert cal.calibrate(dev, gfs_table, fake_distance, PERIODS) == base
