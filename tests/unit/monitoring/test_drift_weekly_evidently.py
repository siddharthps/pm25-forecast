"""The weekly job's real report builder agrees with the rule (#234; D-086, D-088).

- `evidently_build` gives the same distances as `drift.column_distances`, and its drifted count
  is the rule's own, so the saved report and the published verdict can't disagree.
- Its HTML is one standalone page (no script fetched from elsewhere).
- A whole week runs end to end on it: report and summary saved, the flag on the shifted column.
"""

import re
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from airwatch.features.daily import keep_rows
from airwatch.monitoring import drift, weekly
from tests.unit.forecast.fakes import MemoryStore, feature_rows

pytestmark = pytest.mark.evidently

SITES = tuple(f"04013{i:04d}" for i in range(4))
RUN_DAY = date(2026, 12, 14)


def _noisy(days: list[date], rng: np.random.Generator, shift: float = 0.0) -> pd.DataFrame:
    rows = feature_rows(days, SITES)
    for column in drift.DRIFT_NUMERIC:
        rows[column] = rng.normal(10.0, 2.0, len(rows))
    rows["temp_mean"] += shift
    return rows


def _reference(rng: np.random.Generator) -> pd.DataFrame:
    days = [date(year, 12, 1) + timedelta(days=k) for year in (2022, 2023) for k in range(28)]
    return drift.complete_rows(_noisy(days, rng))[["target_day", *drift.DRIFT_COLUMNS]]


def test_the_real_build_agrees_with_the_rule() -> None:
    rng = np.random.default_rng(7)
    reference = _reference(rng)
    current = drift.complete_rows(_noisy([RUN_DAY - timedelta(days=k) for k in range(28)], rng))
    thresholds = dict.fromkeys(drift.DRIFT_COLUMNS, 0.3)
    built = weekly.evidently_build(reference, current, thresholds)
    expected = drift.column_distances(reference, current)
    assert built.distances == pytest.approx(expected, abs=1e-12)
    assert built.drift_count == len(drift.drifted(built.distances, thresholds))
    html = built.html.decode("utf-8")
    assert html.lstrip().startswith("<!DOCTYPE html>")
    assert re.findall(r"<script[^>]*\bsrc=", html) == []


def test_a_week_runs_end_to_end_on_the_real_report() -> None:
    rng = np.random.default_rng(11)
    private, public = MemoryStore(), MemoryStore()
    for k in range(28):
        day = RUN_DAY - timedelta(days=k)
        keep_rows(private, day, _noisy([day], rng, shift=25.0))
    out = weekly.run(
        private,
        public,
        run_day=RUN_DAY,
        reference=_reference(rng),
        thresholds=dict.fromkeys(drift.DRIFT_COLUMNS, 0.5),
        build=weekly.evidently_build,
        written_at=datetime(2026, 12, 14, 13, tzinfo=UTC),
        write=True,
    )
    assert "temp_mean" in out.summary["drifted"]
    assert out.flag
    assert private.objects[weekly.html_key(RUN_DAY)].lstrip().startswith(b"<!DOCTYPE html>")
    assert out.published
