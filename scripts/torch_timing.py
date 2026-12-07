"""#212's first step: what serving the TCN adds to a Prefect Managed run (D-011, D-040).

A one-off timing flow, deployed from `scripts/prefect-torch-timing.yaml` and deleted after.
The deployment installs `requirements/torch-timing.txt`: the daily run's packages plus the
`serve` group (torch's CPU build, scikit-learn). Prefect's run timeline gives the install's
cost; this flow logs the rest: the imports, reading the kept feature rows, and a stand-in
model taken through the daily run's own path (`model_file`, `load_model_file`,
`Served.forecast`). The stand-in has the headline's setting (D-082: a 7-day window,
32 channels) with seeded random weights, so its forecasts mean nothing and are logged only as
a count. It reads the private bucket and writes nothing.

    cd ~/code/pm25-forecast
    AWS_PROFILE=pm25 uv run python scripts/torch_timing.py   # the same steps on this PC
"""

from __future__ import annotations

import logging
import time
from datetime import date

import numpy as np
from prefect import flow

__all__ = ["torch_timing"]

log = logging.getLogger("airwatch.torch_timing")

TARGET = date(2026, 12, 8)
DAYS = 29
SETTING = {"window": 7, "channels": 32}


@flow(name="torch-timing", retries=0)
def torch_timing(target: date = TARGET) -> dict[str, float]:
    """Each step's seconds; the run fails if the forecasts are not one finite value a row."""
    logging.getLogger("airwatch").setLevel(logging.INFO)
    seconds: dict[str, float] = {}
    mark = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal mark
        now = time.perf_counter()
        seconds[name] = round(now - mark, 3)
        mark = now

    import torch  # noqa: PLC0415

    lap("import_torch")
    import sklearn  # noqa: F401, PLC0415

    lap("import_sklearn")
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.features.daily import load_rows  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training.models import FEATURES, SEED, prepared  # noqa: PLC0415
    from airwatch.training.sequence import (  # noqa: PLC0415
        NETWORKS,
        Fitted,
        TCNForecaster,
        inputs_from,
        load_model_file,
        model_file,
    )

    lap("import_airwatch")
    store = S3Store(boto3.client("s3"), get_settings().data_bucket)
    rows = load_rows(store, target, days=DAYS)
    lap("read_rows")
    inputs = inputs_from(rows)
    prep = prepared().fit(inputs[list(FEATURES)])
    x = np.asarray(prep.transform(inputs[list(FEATURES)]), dtype=np.float32)
    torch.manual_seed(SEED)
    net = NETWORKS["TCN"](x.shape[1] + 1, SETTING)
    fitted = Fitted(net, prep, x, 0.0, 1.0, len(inputs), 0)
    data = model_file(TCNForecaster(inputs, **SETTING), fitted)
    lap("build_stand_in")
    served = load_model_file(data)
    lap("load_model_file")
    day = rows[rows["target_day"] == target]
    out = served.forecast(inputs, day)
    lap("forecast")
    if len(out) != len(day) or not np.isfinite(out).all():
        raise RuntimeError(f"forecast_shape: {len(out)} for {len(day)} rows")
    log.info(
        "torch_timing %s: %d days, %d rows read, %d forecasts, model file %d bytes, torch %s",
        target,
        rows["target_day"].nunique(),
        len(rows),
        len(out),
        len(data),
        torch.__version__,
    )
    for name, value in seconds.items():
        log.info("torch_timing %s_s=%.3f", name, value)
    return seconds


if __name__ == "__main__":
    from airwatch.logutil import configure

    configure()
    torch_timing.fn()
