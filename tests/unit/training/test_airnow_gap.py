"""T22's AirNow-vs-AQS gap (#28; D-004, D-077): AirNow days by the label's rule, against labels."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import date

import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.observations.airnow_bulk import MANIFEST_KEY, MonthPart
from airwatch.observations.schema import concat_hourly
from airwatch.training import airnow_gap
from airwatch.training.labels import labels
from tests.unit.features.helpers import PHOENIX, SITE_A, SITE_B, pm_day
from tests.unit.forecast.fakes import MemoryStore

D1, D2, D3 = date(2024, 7, 1), date(2024, 7, 2), date(2024, 7, 3)


def aqs_labels(*days: tuple[str, date, float]) -> pd.DataFrame:
    return labels(concat_hourly(pm_day(d, v, site=s) for s, d, v in days), PHOENIX)


def airnow(*days: tuple[str, date, float | list[float]], hours: int | None = None) -> pd.DataFrame:
    return concat_hourly(pm_day(d, v, site=s, source="airnow", hours=hours) for s, d, v in days)


def test_a_worked_example_gives_the_mean_absolute_and_signed_gaps() -> None:
    """AirNow reads 12, 9 and 21 against AQS's 10, 10 and 20: gaps +2, -1, +1.

    Mean absolute gap (2 + 1 + 1) / 3 = 4/3; mean signed gap (2 - 1 + 1) / 3 = 2/3.
    """
    aqs = aqs_labels((SITE_A, D1, 10.0), (SITE_A, D2, 10.0), (SITE_B, D1, 20.0))
    an = airnow((SITE_A, D1, 12.0), (SITE_A, D2, 9.0), (SITE_B, D1, 21.0))
    out = airnow_gap.measure(an, aqs, PHOENIX)
    assert out["monitor_days"] == 3
    assert out["airnow_vs_aqs_mae_gap"] == pytest.approx(4 / 3)
    assert out["airnow_vs_aqs_mean_signed_gap"] == pytest.approx(2 / 3)
    assert (out["first_day"], out["last_day"]) == ("2024-07-01", "2024-07-02")


def test_an_airnow_day_needs_18_hours_like_a_label() -> None:
    aqs = aqs_labels((SITE_A, D1, 10.0), (SITE_A, D2, 10.0))
    an = pd.concat(
        [airnow((SITE_A, D1, 12.0), hours=17), airnow((SITE_A, D2, 12.0), hours=18)],
        ignore_index=True,
    )
    out = airnow_gap.measure(an, aqs, PHOENIX)
    assert out["monitor_days"] == 1
    assert out["first_day"] == "2024-07-02"
    assert out["only_aqs"] == 1


def test_an_airnow_day_is_the_mean_of_its_hours() -> None:
    hours = [10.0] * 12 + [20.0] * 12
    out = airnow_gap.measure(airnow((SITE_A, D1, hours)), aqs_labels((SITE_A, D1, 15.0)), PHOENIX)
    assert out["airnow_vs_aqs_mae_gap"] == pytest.approx(0.0)


def test_days_in_only_one_source_are_counted_not_paired() -> None:
    aqs = aqs_labels((SITE_A, D1, 10.0), (SITE_A, D3, 10.0))
    an = airnow((SITE_A, D1, 11.0), (SITE_A, D2, 11.0), (SITE_B, D1, 11.0))
    out = airnow_gap.measure(an, aqs, PHOENIX)
    assert (out["monitor_days"], out["only_airnow"], out["only_aqs"]) == (1, 2, 1)


def test_aqs_labels_before_airnows_first_day_are_not_counted_as_missing() -> None:
    aqs = aqs_labels((SITE_A, date(2019, 5, 20), 10.0), (SITE_A, D1, 10.0))
    out = airnow_gap.measure(airnow((SITE_A, D1, 11.0)), aqs, PHOENIX)
    assert out["only_aqs"] == 0


def test_the_gap_is_also_given_by_year_for_description() -> None:
    aqs = aqs_labels((SITE_A, date(2023, 3, 1), 10.0), (SITE_A, D1, 10.0))
    an = airnow((SITE_A, date(2023, 3, 1), 13.0), (SITE_A, D1, 11.0))
    out = airnow_gap.measure(an, aqs, PHOENIX)
    assert out["by_year"] == {
        "2023": {"monitor_days": 1, "mae_gap": pytest.approx(3.0)},
        "2024": {"monitor_days": 1, "mae_gap": pytest.approx(1.0)},
    }


def test_an_airnow_day_after_the_period_is_refused() -> None:
    an = airnow((SITE_A, date(2025, 1, 2), 11.0))
    with pytest.raises(ReportableError, match="outside"):
        airnow_gap.measure(an, aqs_labels((SITE_A, D1, 10.0)), PHOENIX)


def test_the_periods_first_and_last_local_days_are_inside_it() -> None:
    """Phoenix's 2024-12-31 runs to 07 UTC on 2025-01-01: the local day decides, not UTC's."""
    first, last = date(2019, 5, 28), date(2024, 12, 31)
    aqs = aqs_labels((SITE_A, first, 10.0), (SITE_A, last, 10.0))
    out = airnow_gap.measure(airnow((SITE_A, first, 11.0), (SITE_A, last, 11.0)), aqs, PHOENIX)
    assert out["monitor_days"] == 2


def test_no_pairs_at_all_is_refused() -> None:
    with pytest.raises(
        airnow_gap.NoPairsError, match=r"^no monitor-day has both an AirNow day and an AQS label$"
    ):
        airnow_gap.measure(airnow((SITE_A, D1, 11.0)), aqs_labels((SITE_B, D1, 10.0)), PHOENIX)


def seeded(months: list[MonthPart]) -> tuple[MemoryStore, pd.DataFrame]:
    store, frames, parts = MemoryStore(), [], {}
    for part in months:
        df = airnow((SITE_A, date(part.year, part.month, 1), 11.0))
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        store.put(part.key, buf.getvalue())
        parts[part.key] = {"sha256": hashlib.sha256(buf.getvalue()).hexdigest(), "rows": len(df)}
        frames.append(df)
    store.put(MANIFEST_KEY, json.dumps({"version": 1, "parts": parts}).encode())
    return store, pd.concat(frames, ignore_index=True)


ALL = [MonthPart(y, m) for y in range(2019, 2025) for m in range(1, 13) if (y, m) >= (2019, 5)]


def test_the_loader_reads_every_recorded_month() -> None:
    store, expected = seeded(ALL)
    got = airnow_gap.load_airnow(store)
    assert len(got) == len(expected)
    assert got["site_id"].eq(SITE_A).all()


def test_an_incomplete_download_is_refused() -> None:
    store, _ = seeded(ALL[:-1])
    with pytest.raises(
        airnow_gap.IncompleteDownloadError, match=r"^1 month\(s\) not downloaded yet, from 2024-12$"
    ):
        airnow_gap.load_airnow(store)


def test_a_file_that_does_not_match_its_checksum_is_refused() -> None:
    store, _ = seeded(ALL)
    store.objects[ALL[3].key] = store.objects[ALL[4].key]
    with pytest.raises(airnow_gap.IncompleteDownloadError, match="checksum"):
        airnow_gap.load_airnow(store)


def test_the_report_states_the_gaps_and_a_row_per_year() -> None:
    summary = {
        "monitor_days": 3,
        "first_day": "2023-03-01",
        "last_day": "2024-07-01",
        "airnow_vs_aqs_mae_gap": 4 / 3,
        "airnow_vs_aqs_mean_signed_gap": -2 / 3,
        "only_airnow": 5,
        "only_aqs": 7,
        "by_year": {
            "2023": {"monitor_days": 1, "mae_gap": 2.0},
            "2024": {"monitor_days": 2, "mae_gap": 1.0},
        },
    }
    assert airnow_gap._markdown(summary) == (
        "# AirNow against AQS, per monitor-day (D-077)\n"
        "\n"
        "3 monitor-days, 2023-03-01 to 2024-07-01: mean absolute gap 1.333, "
        "mean signed gap (AirNow minus AQS) -0.667. Only AirNow 5, only AQS 7.\n"
        "\n"
        "| Year | Monitor-days | Mean absolute gap |\n"
        "| --- | ---: | ---: |\n"
        "| 2023 | 1 | 2.000 |\n"
        "| 2024 | 2 | 1.000 |\n"
    )
