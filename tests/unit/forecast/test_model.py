"""The promoted model's forecast in the daily run (#212, D-084): its pure parts.

- A window reads the target day's rows as built that morning and the kept rows of the days
  before it, never a day after the target.
- Each monitor's forecast records how many of its window's days were padded (D-075); a monitor
  without its target-day row is listed with a reason, never given another forecaster's number.
- A forecast that isn't a finite number is refused.
- A model file that won't load, or whose model differs from the pointer's method, refuses the
  run (a trust problem, D-066), naming only the error's type.

A fake served model stands in for torch here; the TCN itself is in `test_serve_tcn.py`.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.features.daily import encode_rows, rows_key
from airwatch.forecast.model import (
    ModelForecastError,
    model_forecasts,
    padded_days,
    serve_promoted,
    window_rows,
)
from airwatch.forecast.pointer import Pointer, PointerError
from tests.unit.forecast.fakes import SITES, TARGET, FakeServed, MemoryStore, feature_rows

A, B = SITES


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def kept(*spans: list[date], sites: tuple[str, ...] = SITES) -> MemoryStore:
    store = MemoryStore()
    for span in spans:
        for day in span:
            store.put(rows_key(day), encode_rows(feature_rows([day], sites)))
    return store


def pointer(method: str = "tcn") -> Pointer:
    return Pointer(
        model_key="models/promoted/" + "0" * 64 + ".bin",
        sha256="0" * 64,
        features_version="D-062",
        method=method,
        mlflow_run_id="run",
        promoted_at_utc="2026-12-08T18:00:00Z",
    )


def test_a_window_reads_the_kept_days_before_the_target_then_this_mornings_rows() -> None:
    store = kept(days(TARGET - timedelta(days=10), TARGET - timedelta(days=1)))
    today = feature_rows([TARGET])
    rows = window_rows(store, TARGET, today, window=3)
    assert sorted(set(rows["target_day"])) == days(TARGET - timedelta(days=2), TARGET)
    assert len(rows) == 3 * len(SITES)


def test_this_mornings_rows_win_over_a_kept_copy_of_the_target_day() -> None:
    store = kept([TARGET])
    today = feature_rows([TARGET], pm=99.0)
    rows = window_rows(store, TARGET, today, window=1)
    assert list(rows["pm_mean_d1"]) == [99.0, 99.0]


def test_without_this_mornings_rows_the_kept_target_day_is_read() -> None:
    store = kept([TARGET])
    rows = window_rows(store, TARGET, None, window=2)
    assert set(rows["target_day"]) == {TARGET}


def test_a_kept_day_after_the_target_is_never_read() -> None:
    store = kept(days(TARGET - timedelta(days=2), TARGET + timedelta(days=3)))
    rows = window_rows(store, TARGET, None, window=3)
    assert max(rows["target_day"]) == TARGET


def test_this_mornings_rows_for_another_day_are_refused() -> None:
    with pytest.raises(ValueError, match=r"^rows for 2026-11-22 given as 2026-11-21$"):
        window_rows(MemoryStore(), TARGET, feature_rows([TARGET + timedelta(days=1)]), window=3)


def test_padded_days_count_each_window_day_without_its_row() -> None:
    today = feature_rows([TARGET])
    inputs = window_rows(kept([TARGET - timedelta(days=1)], sites=(A,)), TARGET, today, window=3)
    assert padded_days(inputs, today, window=3) == [1, 2]


def test_each_monitor_gets_its_windows_forecast_and_padding() -> None:
    store = kept(days(TARGET - timedelta(days=2), TARGET - timedelta(days=1)))
    rows = window_rows(store, TARGET, feature_rows([TARGET], pm=12.0), window=3)
    forecasts, missing = model_forecasts(FakeServed(), rows, TARGET, SITES)
    assert forecasts == [
        {"site_id": A, "forecast_ug_m3": pytest.approx((10 + 10 + 12) / 3), "padded_days": 0},
        {"site_id": B, "forecast_ug_m3": pytest.approx((10 + 10 + 12) / 3), "padded_days": 0},
    ]
    assert missing == []


def test_a_monitor_without_its_target_day_row_is_listed_with_a_reason() -> None:
    rows = window_rows(MemoryStore(), TARGET, feature_rows([TARGET], sites=(B,)), window=3)
    forecasts, missing = model_forecasts(FakeServed(), rows, TARGET, SITES)
    assert [f["site_id"] for f in forecasts] == [B]
    assert forecasts[0]["padded_days"] == 2
    assert missing == [{"site_id": A, "reason": "no_feature_row"}]


def test_no_target_day_rows_give_no_forecasts_and_list_every_monitor() -> None:
    rows = window_rows(kept([TARGET - timedelta(days=1)]), TARGET, None, window=3)
    served = FakeServed()
    forecasts, missing = model_forecasts(served, rows, TARGET, SITES)
    assert forecasts == []
    assert missing == [{"site_id": s, "reason": "no_feature_row"} for s in SITES]
    assert served.latest_input_day is None


def test_the_model_is_never_given_a_day_after_the_target() -> None:
    rows = feature_rows(days(TARGET - timedelta(days=2), TARGET + timedelta(days=2)))
    served = FakeServed()
    forecasts, _ = model_forecasts(served, rows, TARGET, SITES)
    assert served.latest_input_day == TARGET
    assert forecasts[0]["forecast_ug_m3"] == pytest.approx(11.0)


def test_a_forecast_that_is_not_finite_is_refused_by_count() -> None:
    rows = feature_rows([TARGET])
    with pytest.raises(ModelForecastError, match=r"^2026-11-21: 2 forecast\(s\) not finite$"):
        model_forecasts(FakeServed(bad=True), rows, TARGET, SITES)
    assert issubclass(ModelForecastError, ReportableError)


def test_a_promoted_file_whose_model_matches_the_pointer_is_served() -> None:
    served = FakeServed(model="TCN")
    assert serve_promoted(pointer("tcn"), b"file", lambda _: served) is served


def test_a_pointer_naming_another_model_than_the_files_refuses_the_run() -> None:
    with pytest.raises(
        PointerError, match=r"^pointer_method_mismatch: the pointer says lstm, the file holds tcn$"
    ):
        serve_promoted(pointer("lstm"), b"file", lambda _: FakeServed(model="TCN"))


def test_a_model_file_that_will_not_load_refuses_the_run_by_type_only() -> None:
    def unreadable(_: bytes) -> FakeServed:
        raise ValueError("secret detail from inside the file")

    with pytest.raises(PointerError) as caught:
        serve_promoted(pointer(), b"file", unreadable)
    assert str(caught.value) == (
        f"model_file_unreadable: models/promoted/{'0' * 64}.bin (ValueError)"
    )
    assert caught.value.__cause__ is None


def test_the_promoted_files_bytes_are_what_is_served() -> None:
    given: list[bytes] = []

    def serve(data: bytes) -> FakeServed:
        given.append(data)
        return FakeServed()

    serve_promoted(pointer(), b"the file", serve)
    assert given == [b"the file"]


def test_rows_for_several_wrong_days_are_named_in_order() -> None:
    late = feature_rows([TARGET + timedelta(days=2), TARGET + timedelta(days=1)])
    with pytest.raises(ValueError, match=r"^rows for 2026-11-22, 2026-11-23 given as 2026-11-21$"):
        window_rows(MemoryStore(), TARGET, late, window=3)


def test_a_two_day_window_reads_the_kept_day_before_and_the_kept_target_once() -> None:
    store = kept([TARGET - timedelta(days=2), TARGET - timedelta(days=1), TARGET])
    rows = window_rows(store, TARGET, None, window=2)
    assert sorted(rows["target_day"]) == sorted([TARGET - timedelta(days=1), TARGET] * len(SITES))


def test_no_rows_at_all_list_every_monitor_with_its_reason() -> None:
    assert model_forecasts(FakeServed(), pd.DataFrame(), TARGET, (B, A)) == (
        [],
        [{"site_id": A, "reason": "no_feature_row"}, {"site_id": B, "reason": "no_feature_row"}],
    )


def test_rows_only_after_the_target_give_no_forecasts_and_list_every_monitor() -> None:
    """A row dated after the target is never read, even when it is the only row (#350)."""
    rows = feature_rows(days(TARGET + timedelta(days=1), TARGET + timedelta(days=2)))
    served = FakeServed()
    forecasts, missing = model_forecasts(served, rows, TARGET, SITES)
    assert forecasts == []
    assert missing == [{"site_id": s, "reason": "no_feature_row"} for s in SITES]
    assert served.latest_input_day is None


class ShortServed(FakeServed):
    """A model that returns one forecast fewer than the rows it was given."""

    def forecast(self, inputs: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray:
        return super().forecast(inputs, rows)[:-1]


def test_a_model_returning_too_few_forecasts_is_refused_not_cut_short() -> None:
    """Each monitor gets its own row's forecast: a short answer fails, never shifts (#350)."""
    with pytest.raises(ValueError, match=r"^zip\(\) argument 2 is shorter than argument 1$"):
        model_forecasts(ShortServed(), feature_rows([TARGET]), TARGET, SITES)
