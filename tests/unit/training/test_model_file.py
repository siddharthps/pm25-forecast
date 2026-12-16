"""A sequence model as a file the registry promotes (#207, D-066, D-082).

The file holds the network's weights, the fitted preparation and the setting. Loaded back, it
forecasts exactly what the fitted model did, from no more than each row's window of input days
(what the daily run will keep, #211), and it refuses a file made for other features.
"""

from __future__ import annotations

import io
import json
import pickle
import zipfile
from collections.abc import Callable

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
    assert (loaded.model, loaded.setting) == (model.NAME, model.setting)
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


def altered(data: bytes, name: str, change: Callable[[bytes], bytes]) -> bytes:
    """The model file with one of its parts changed."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(buffer, "w") as out:
        for part in src.namelist():
            body = src.read(part)
            out.writestr(part, change(body) if part == name else body)
    return buffer.getvalue()


def meta_with(**changes: object) -> Callable[[bytes], bytes]:
    return lambda body: json.dumps(json.loads(body) | changes).encode()


def test_a_file_for_other_features_is_refused() -> None:
    model, fit, _ = fitted("tcn")
    data = altered(model_file(model, fit), "meta.json", meta_with(features=list(FEATURES)[:-1]))
    with pytest.raises(ValueError, match=r"^the model file's features differ from this code's$"):
        load_model_file(data)


def test_a_file_for_an_unknown_model_is_refused() -> None:
    model, fit, _ = fitted("tcn")
    data = altered(model_file(model, fit), "meta.json", meta_with(model="GRU"))
    with pytest.raises(ValueError, match=r"^the model file's model is unknown: GRU$"):
        load_model_file(data)


class Planted:
    """Not a tensor: torch's weights-only loader must refuse to rebuild it."""


def planted(_body: bytes) -> bytes:
    import torch  # noqa: PLC0415  (only the lstm job may load it)

    out = io.BytesIO()
    torch.save({"x": Planted()}, out)
    return out.getvalue()


def test_weights_that_are_not_plain_tensors_are_refused() -> None:
    model, fit, _ = fitted("tcn")
    with pytest.raises(pickle.UnpicklingError, match="Weights only load failed"):
        load_model_file(altered(model_file(model, fit), "weights.pt", planted))


@pytest.mark.filterwarnings(
    "ignore:Environment variable TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD detected:UserWarning"
)
def test_the_weights_only_loader_holds_when_the_environment_turns_its_default_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD` turns off torch's weights-only default, not an
    explicit `weights_only=True`: the planted object is still refused (#316). torch's warning
    about that switch is ignored, so the planted object itself is what the test judges."""
    monkeypatch.setenv("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
    model, fit, _ = fitted("tcn")
    with pytest.raises(pickle.UnpicklingError, match="Weights only load failed"):
        load_model_file(altered(model_file(model, fit), "weights.pt", planted))
