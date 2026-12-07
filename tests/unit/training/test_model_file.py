"""A sequence model as a file the registry promotes (#207, D-066, D-082).

The file holds the network's weights, the fitted preparation and the setting. Loaded back, it
forecasts exactly what the fitted model did, from no more than each row's window of input days
(what the daily run will keep, #211), and it refuses a file made for other features.
"""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from airwatch.training import sequence
from airwatch.training.models import FEATURES
from airwatch.training.sequence import inputs_from, load_model_file, model_file
from tests.unit.training.test_sequence import daily, small, split

pytestmark = pytest.mark.lstm


def fitted(kind: str) -> tuple[sequence.SequenceForecaster, sequence.Fitted, pd.DataFrame]:
    table = daily("2017-01-01", "2019-03-31")
    train, valid = split(table)
    model = small(inputs_from(table), kind)
    return model, model.fit(train), valid


@pytest.mark.parametrize("kind", ["lstm", "tcn"])
def test_a_loaded_file_forecasts_exactly_what_the_fitted_model_did(kind: str) -> None:
    model, fit, valid = fitted(kind)
    expected = model.forecast(fit, valid)
    loaded = load_model_file(model_file(model, fit))
    got = loaded.forecast(model.inputs, valid)
    np.testing.assert_array_equal(got, expected)


def test_fit_then_forecast_is_the_cv_call() -> None:
    table = daily("2017-01-01", "2019-03-31")
    train, valid = split(table)
    once = small(inputs_from(table), "tcn")
    again = small(inputs_from(table), "tcn")
    np.testing.assert_array_equal(
        once(train, valid).to_numpy(), again.forecast(again.fit(train), valid)
    )


def test_a_row_needs_only_its_windows_days() -> None:
    """The daily run keeps a short history (#211): inputs older than the window don't change
    a forecast."""
    model, fit, valid = fitted("tcn")
    loaded = load_model_file(model_file(model, fit))
    rows = valid[valid["target_day"] == valid["target_day"].max()]
    day = pd.Timestamp(rows["target_day"].iloc[0])
    first = day - pd.Timedelta(days=model.window - 1)
    recent = model.inputs[pd.to_datetime(model.inputs["target_day"]).between(first, day)]
    np.testing.assert_array_equal(
        loaded.forecast(recent, rows), loaded.forecast(model.inputs, rows)
    )


def test_the_file_names_its_model_setting_and_features() -> None:
    model, fit, _ = fitted("tcn")
    with zipfile.ZipFile(io.BytesIO(model_file(model, fit))) as z:
        meta = json.loads(z.read("meta.json"))
    assert meta["model"] == "TCN"
    assert meta["setting"] == {"window": model.window, "channels": 4}
    assert meta["features"] == list(FEATURES)
    assert (meta["rows"], meta["passes"]) == (fit.rows, fit.passes)


def test_a_file_for_other_features_is_refused() -> None:
    model, fit, _ = fitted("tcn")
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(model_file(model, fit))) as src,
        zipfile.ZipFile(buffer, "w") as out,
    ):
        for name in src.namelist():
            data = src.read(name)
            if name == "meta.json":
                meta = json.loads(data)
                meta["features"] = meta["features"][:-1]
                data = json.dumps(meta).encode()
            out.writestr(name, data)
    with pytest.raises(ValueError, match=r"^the model file's features differ from this code's$"):
        load_model_file(buffer.getvalue())
