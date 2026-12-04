"""The LSTM and the TCN as CV forecasters (#26, T20, D-075; #27, T21, D-076).

A row's window is its monitor's last days of inputs, its own day last, read from a table of
every day's features that holds no label; a day with no row is zeros with a "padded" flag.
Training stops on the latest year of the training rows, then refits on all of them for the
best pass count, on one thread in PyTorch's deterministic mode, so a rerun is identical.
Both share one harness, so its tests run on both (`kind`). Every test that loads torch
carries `lstm` and runs in its own CI job (D-075).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from airwatch.features.build import FEATURE_COLUMNS
from airwatch.training import sequence
from airwatch.training.sequence import (
    EarlyStop,
    LSTMForecaster,
    NoFiniteErrorError,
    TCNForecaster,
    TooLittleHistoryError,
    inputs_from,
    key_index,
    windows,
)

MONITORS = ("040130019", "040131003")
NUMERIC = [c for c in FEATURE_COLUMNS if c not in ("monitor", "day_of_week")]


def daily(
    first: str, last: str, monitors: tuple[str, ...] = MONITORS, seed: int = 0
) -> pd.DataFrame:
    """Every monitor on every day; the label is twice the day's temperature, plus noise."""
    days = pd.date_range(first, last, freq="D")
    rng = np.random.default_rng(seed)
    n = len(days) * len(monitors)
    out = pd.DataFrame(
        {
            "target_day": np.tile(days, len(monitors)),
            "monitor": pd.Categorical(np.repeat(monitors, len(days)), categories=MONITORS),
        }
    )
    for c in NUMERIC:
        out[c] = rng.normal(10, 3, n)
    out["day_of_week"] = out["target_day"].dt.day_of_week
    out["fireworks_day"] = 0
    out["pm_hours_d1"] = 24
    out["label"] = 2.0 * out["temp_mean"] + rng.normal(0, 1, n)
    return out


def split(table: pd.DataFrame, year: int = 2019) -> tuple[pd.DataFrame, pd.DataFrame]:
    """D-065's outer fold for `year`: training to 30 December before it, then the year."""
    days = table["target_day"]
    train = table[days <= f"{year - 1}-12-30"]
    return train, table[days.dt.year == year]


KINDS = ("lstm", "tcn")


def small(inputs: pd.DataFrame, kind: str = "lstm", **kw: int) -> sequence.SequenceForecaster:
    """A quick forecaster of either kind; `size` is the LSTM's hidden size or the TCN's
    channels."""
    size = kw.pop("size", 4)
    args = {"window": 3, "max_epochs": 3, "patience": 1} | kw
    if kind == "tcn":
        return TCNForecaster(inputs, channels=size, **args)
    return LSTMForecaster(inputs, hidden=size, **args)


def test_the_inputs_are_the_features_without_the_label() -> None:
    table = daily("2018-01-01", "2018-01-10")
    inputs = inputs_from(table)
    assert list(inputs.columns) == ["target_day", *FEATURE_COLUMNS]
    assert "label" not in inputs


def test_a_window_holds_the_monitors_last_days_oldest_first_and_pads_the_rest() -> None:
    """Row values are their place in `inputs`, so each step shows which day it read: 5 January
    reads 3 to 5 January of the same monitor, unpadded; 3 January reads 1 to 3 January; 1
    January has two days before the monitor's first, padded and flagged."""
    table = daily("2018-01-01", "2018-01-05")
    inputs = inputs_from(table)
    x = np.arange(len(inputs), dtype=np.float32).reshape(-1, 1)
    first = table["monitor"] == MONITORS[1]
    rows = table[first].iloc[[0, 2, 4]]
    out = windows(x, key_index(inputs), rows, 3)
    assert out.shape == (3, 3, 2)
    other = int(np.flatnonzero(first)[0])
    np.testing.assert_array_equal(out[2, :, 0], [other + 2, other + 3, other + 4])
    np.testing.assert_array_equal(out[2, :, 1], [0, 0, 0])
    np.testing.assert_array_equal(out[1, :, 0], [other, other + 1, other + 2])
    np.testing.assert_array_equal(out[0, :, 0], [0, 0, other])
    np.testing.assert_array_equal(out[0, :, 1], [1, 1, 0])


def test_a_window_skips_a_missing_day_as_padding_not_an_older_one() -> None:
    table = daily("2018-01-01", "2018-01-05", monitors=MONITORS[:1])
    inputs = inputs_from(table[table["target_day"] != "2018-01-04"]).reset_index(drop=True)
    x = np.arange(len(inputs), dtype=np.float32).reshape(-1, 1) + 1
    out = windows(x, key_index(inputs), table.iloc[[4]], 3)
    np.testing.assert_array_equal(out[0, :, 0], [3, 0, 4])
    np.testing.assert_array_equal(out[0, :, 1], [0, 1, 0])


@pytest.mark.parametrize("kind", KINDS)
def test_inputs_holding_a_label_are_refused(kind: str) -> None:
    name = kind.upper()
    with pytest.raises(ValueError, match=rf"^the {name}'s inputs must hold no label$"):
        small(daily("2018-01-01", "2018-01-10"), kind)


@pytest.mark.parametrize("kind", KINDS)
def test_inputs_with_a_day_twice_are_refused(kind: str) -> None:
    inputs = inputs_from(daily("2018-01-01", "2018-01-10"))
    name = kind.upper()
    with pytest.raises(ValueError, match=rf"^the {name}'s inputs hold a monitor's day twice$"):
        small(pd.concat([inputs, inputs.iloc[[3]]]), kind)


def test_early_stopping_ends_after_patience_passes_without_a_new_lowest() -> None:
    """Lowest at pass 2; passes 3 and 4 don't beat it (a tie doesn't count): stop after 4."""
    watch = EarlyStop(patience=2)
    said = [watch.stop(epoch, error) for epoch, error in enumerate([5.0, 4.0, 4.5, 4.0], 1)]
    assert said == [False, False, False, True]
    assert watch.best == 2


def test_early_stopping_keeps_going_while_the_error_falls() -> None:
    watch = EarlyStop(patience=1)
    assert not any(watch.stop(epoch, 10.0 - epoch) for epoch in range(1, 8))
    assert watch.best == 7


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_every_row_gets_a_forecast_and_a_rerun_is_identical(kind: str) -> None:
    """Blanks in the inputs (the values a window reads) are filled and flagged, not spread."""
    table = daily("2016-01-01", "2019-03-31")
    table.loc[table.index[::4], ["temp_mean", "pm_mean_d2"]] = np.nan
    train, valid = split(table)
    inputs = inputs_from(table)
    first = small(inputs, kind)(train, valid)
    again = small(inputs, kind)(train, valid)
    assert first.index.equals(valid.index)
    assert first.notna().all()
    assert first.to_numpy().tobytes() == again.to_numpy().tobytes()


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_a_forecast_never_depends_on_the_rows_being_scored(kind: str) -> None:
    table = daily("2016-01-01", "2019-03-31")
    train, valid = split(table)
    inputs = inputs_from(table)
    fn = small(inputs, kind)
    together = fn(train, valid)
    halves = pd.concat([fn(train, valid.iloc[:40]), fn(train, valid.iloc[40:])])
    relabelled = fn(train, valid.assign(label=1e6))
    pd.testing.assert_series_equal(halves, together)
    pd.testing.assert_series_equal(relabelled, together)


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_it_stops_on_the_latest_training_year_then_refits_on_every_row(kind: str) -> None:
    table = daily("2016-01-01", "2019-03-31")
    train, valid = split(table)
    fn = small(inputs_from(table), kind, max_epochs=6, patience=2)
    fn(train, valid)
    (run,) = fn.history
    last = train["target_day"].dt.year == 2018
    assert run["stop_rows"] == int(last.sum())
    assert run["fit_rows"] == int((~last).sum())
    assert run["refit_rows"] == len(train)
    assert 1 <= run["best_epoch"] <= run["stopped_after"] <= 6
    assert run["stopped_after"] == 6 or run["stopped_after"] - run["best_epoch"] == 2
    assert run["refit_epochs"] == run["best_epoch"]


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_it_trains_on_one_thread(kind: str) -> None:
    import torch  # noqa: PLC0415  (only the lstm job may load it)

    table = daily("2016-01-01", "2019-01-31")
    torch.set_num_threads(3)
    small(inputs_from(table), kind)(*split(table))
    assert torch.get_num_threads() == sequence.THREADS == 1


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_it_learns_the_label_from_the_inputs(kind: str) -> None:
    """The label is twice the day's temperature: the model's MAE is well under the label's own
    spread (guessing the training mean)."""
    table = daily("2015-01-01", "2019-06-30", monitors=MONITORS[:1], seed=3)
    train, valid = split(table)
    fn = small(inputs_from(table), kind, size=8, max_epochs=40, patience=5)
    yhat = fn(train, valid)
    mae = float(np.mean(np.abs(yhat - valid["label"])))
    guess = float(np.mean(np.abs(train["label"].mean() - valid["label"])))
    assert mae < 0.5 * guess


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_training_rows_from_one_year_only_are_refused(kind: str) -> None:
    table = daily("2018-01-01", "2019-01-31")
    with pytest.raises(TooLittleHistoryError, match="too_little_history: 2018"):
        small(inputs_from(table), kind)(*split(table))


def test_labels_are_scaled_to_the_training_rows_mean_and_spread() -> None:
    np.testing.assert_array_equal(
        sequence._scaled(np.array([10.0, 16.0, 4.0]), 10.0, 3.0), [0.0, 2.0, -2.0]
    )


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_training_stops_early_once_the_stopping_year_stops_improving(kind: str) -> None:
    """Labels of pure noise: the net soon overfits, so the stopping year's error stops falling
    long before the cap, and the refit uses the best pass count."""
    table = daily("2016-01-01", "2019-03-31")
    table["label"] = np.random.default_rng(5).normal(10, 3, len(table))
    train, valid = split(table)
    fn = small(inputs_from(table), kind, size=16, max_epochs=40, patience=2)
    fn(train, valid)
    (run,) = fn.history
    assert run["stopped_after"] < 40
    assert run["stopped_after"] - run["best_epoch"] == 2
    assert run["refit_epochs"] == run["best_epoch"]


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_a_stopping_year_without_a_finite_error_is_refused(kind: str) -> None:
    """Blank labels in the latest training year give no finite error to stop on; refitting for
    0 passes would forecast from an untrained net."""
    table = daily("2016-01-01", "2019-01-31")
    train, valid = split(table)
    train = train.assign(label=train["label"].where(train["target_day"].dt.year < 2018))
    with pytest.raises(NoFiniteErrorError, match=r"^no_finite_error: 2018$"):
        small(inputs_from(table), kind)(train, valid)


@pytest.mark.lstm
@pytest.mark.parametrize("kind", KINDS)
def test_no_rows_to_forecast_give_no_forecasts(kind: str) -> None:
    table = daily("2016-01-01", "2019-01-31")
    train, valid = split(table)
    out = small(inputs_from(table), kind)(train, valid.iloc[:0])
    assert out.empty
    assert out.dtype == float
