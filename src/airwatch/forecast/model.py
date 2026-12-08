"""The promoted model's forecast in the daily run (#212, D-084).

- **Serving:** the pointer's model file, its SHA-256 already checked (`pointer.load_model`), is
  read with `serve`, the training code's `load_model_file`. A file that won't load, or whose
  model differs from the pointer's `method`, refuses the run (D-066): a trust problem, not a
  data gap. The refusal names the key and the error's type, never what the file held.
- **Window rows:** the kept rows of the `window - 1` days before the target day (D-083), then
  the target day's rows as built this morning (held in memory, so a dry run works), or their
  kept copy when none are handed in. No row dated after the target day reaches the model.
- **Forecasts:** one per monitor with a target-day row, with how many of its window's days were
  padded (D-075); a monitor without that row is listed with a reason, and no other forecaster
  stands in for it. A forecast that isn't a finite number is refused, so the run issues
  persistence for the day and fails after its other steps (`ModelFallbackError`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.daily import load_rows
from airwatch.forecast.pointer import Pointer, PointerError
from airwatch.training.sequence import inputs_from, key_index

if TYPE_CHECKING:
    from airwatch.forecast.record import Store

__all__ = [
    "NO_FEATURE_ROW",
    "ModelFallbackError",
    "ModelForecastError",
    "Serve",
    "ServedModel",
    "model_forecasts",
    "padded_days",
    "serve_promoted",
    "window_rows",
]

NO_FEATURE_ROW = "no_feature_row"


class ServedModel(Protocol):
    """What the daily run needs from a loaded model file (`training.sequence.Served`)."""

    @property
    def model(self) -> str: ...

    @property
    def setting(self) -> dict[str, int]: ...

    def forecast(self, inputs: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray: ...


Serve = Callable[[bytes], ServedModel]


class ModelForecastError(ReportableError):
    """The model gave a forecast that isn't a finite number."""


class ModelFallbackError(ReportableError):
    """The day issued persistence because the model couldn't forecast (D-084)."""


def serve_promoted(pointer: Pointer, data: bytes, serve: Serve) -> ServedModel:
    """The promoted file, loaded; refused if it won't load or holds another model."""
    try:
        served = serve(data)
    except Exception as exc:
        raise PointerError(
            f"model_file_unreadable: {pointer.model_key} ({type(exc).__name__})"
        ) from None
    held = served.model.lower()
    if held != pointer.method:
        raise PointerError(
            f"pointer_method_mismatch: the pointer says {pointer.method}, the file holds {held}"
        )
    return served


def window_rows(
    store: Store, target: date, today: pd.DataFrame | None, *, window: int
) -> pd.DataFrame:
    """The rows the target day's windows read: kept days before it, then the day's own rows."""
    if today is not None and not today.empty:
        found = {pd.Timestamp(d).date() for d in today["target_day"]}
        if found != {target}:
            given = ", ".join(sorted(str(d) for d in found))
            raise ValueError(f"rows for {given} given as {target}")
    past = load_rows(store, target - timedelta(days=1), days=window - 1) if window > 1 else None
    own = today if today is not None else load_rows(store, target, days=1)
    frames = [f for f in (past, own) if f is not None and not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def padded_days(inputs: pd.DataFrame, rows: pd.DataFrame, *, window: int) -> list[int]:
    """For each row, how many of its window's days have no row in `inputs` (D-075)."""
    index = key_index(inputs)
    days = pd.to_datetime(rows["target_day"])
    counts = np.zeros(len(rows), dtype=int)
    for back in range(window):
        shifted = rows.assign(target_day=days - pd.Timedelta(days=back))
        counts += index.get_indexer(key_index(shifted)) < 0
    return [int(c) for c in counts]


def model_forecasts(
    served: ServedModel, rows: pd.DataFrame, target: date, sites: Sequence[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Each monitor's forecast for `target` and its padding; the monitors without a row."""
    wanted = sorted(set(sites))
    if rows.empty:
        return [], [{"site_id": s, "reason": NO_FEATURE_ROW} for s in wanted]
    days = [pd.Timestamp(d).date() for d in rows["target_day"]]
    known = rows.loc[np.array([d <= target for d in days], dtype=bool)].reset_index(drop=True)
    on_target = np.array([d == target for d in days if d <= target], dtype=bool)
    today = known.loc[on_target & known["monitor"].astype(str).isin(wanted).to_numpy()]
    today = today.iloc[np.argsort(today["monitor"].astype(str).to_numpy(), kind="stable")]
    have = [str(m) for m in today["monitor"]]
    missing = [{"site_id": s, "reason": NO_FEATURE_ROW} for s in wanted if s not in have]
    if today.empty:
        return [], missing
    inputs = inputs_from(known)
    values = np.asarray(served.forecast(inputs, today), dtype=float)
    bad = int((~np.isfinite(values)).sum())
    if bad:
        raise ModelForecastError(f"{target}: {bad} forecast(s) not finite")
    padded = padded_days(inputs, today, window=served.setting["window"])
    forecasts = [
        {"site_id": site, "forecast_ug_m3": float(value), "padded_days": pad}
        for site, value, pad in zip(have, values, padded, strict=True)
    ]
    return forecasts, missing
