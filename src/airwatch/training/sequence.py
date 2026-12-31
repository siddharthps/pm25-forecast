"""The LSTM and the TCN as CV forecasters (#26, T20, D-075; #27, T21, D-076).

Both share one harness; only the network differs.

- **Windows:** a row's window is its monitor's last `window` days of the 21 D-062 features,
  oldest first, its own day last. They come from `inputs`, a table of every day's features
  with no label in it, so a January window may hold the gap day's inputs, as the live run's
  would (D-075). A window only looks back: no input dated after a row's day reaches its
  forecast. A day with no row (before a monitor's first) is zeros with a "padded" flag.
- **Preparation:** Ridge's (`models.prepared`): blanks filled with the training median and
  flagged, numbers scaled, the monitor and the day of week one-hot. It is fitted on the rows
  being trained on, then applied to every day a window reads.
- **Training:** the latest year of the training rows is held out to stop on: up to 100 passes,
  stopping after 10 without a lower MAE there. A fresh model is then fitted on all the
  training rows for the best pass count. Adam at 0.001, batches of 256, dropout 0.2 on the
  last day's output before the head, squared-error loss (as the trees), the fixed seed, one
  thread and PyTorch's deterministic mode, so a rerun is identical.
- **Networks:** the LSTM is one layer (D-075). The TCN is one causal dilated filter layer per
  block (kernel 3, ReLU, a shortcut), dilations 1, 2, 4, … until the reach covers the window
  (D-076): a position reads only itself and earlier days.

- **The model file (#207, D-082):** `model_file` writes a fitted model as a zip: the network's
  weights (read back by torch's weights-only loader), the fitted preparation, and `meta.json`
  with the model, its setting, the features and the label's scale. `load_model_file` refuses a
  file made for other features; its `forecast` reads each row's window from the inputs given,
  so the daily run needs only each monitor's last `window` days (#211).

torch is imported only inside the functions that train or forecast: it costs 4.6 s per import,
paid by every test worker that loads it (#178).
"""

from __future__ import annotations

import io
import json
import pickle
import zipfile
from abc import ABC, abstractmethod
from dataclasses import KW_ONLY, dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.training.models import FEATURES, SEED, prepared

if TYPE_CHECKING:
    from sklearn.compose import ColumnTransformer

__all__ = [
    "BATCH",
    "DROPOUT",
    "KERNEL",
    "MAX_EPOCHS",
    "PATIENCE",
    "RATE",
    "THREADS",
    "EarlyStop",
    "Fitted",
    "LSTMForecaster",
    "NoFiniteErrorError",
    "SequenceForecaster",
    "Served",
    "TCNForecaster",
    "TooLittleHistoryError",
    "dilations",
    "inputs_from",
    "key_index",
    "load_model_file",
    "model_file",
    "windows",
]

RATE = 1e-3
BATCH = 256
DROPOUT = 0.2
MAX_EPOCHS = 100
PATIENCE = 10
THREADS = 1
PREDICT_CHUNK = 4096
KERNEL = 3


class EarlyStop:
    """Tracks the pass with the lowest error; says stop once `patience` passes in a row have
    not beaten it."""

    def __init__(self, patience: int) -> None:
        self.patience = patience
        self.best = 0
        self._lowest = float("inf")

    def stop(self, epoch: int, error: float) -> bool:
        if error < self._lowest:
            self.best, self._lowest = epoch, error
            return False
        return epoch - self.best >= self.patience


class NoFiniteErrorError(ReportableError):
    """No training pass gave a finite error on the stopping year, so there is no pass count to
    refit with: the training diverged, or the year's labels are blank."""


class TooLittleHistoryError(ReportableError):
    """The training rows hold one year only, so there is no earlier year to fit while the
    latest one decides when to stop."""


def inputs_from(table: pd.DataFrame) -> pd.DataFrame:
    """Every day's features from the run's table, without its label or anything else."""
    return table[["target_day", *FEATURES]].reset_index(drop=True)


def _keys(rows: pd.DataFrame, back: int = 0) -> pd.MultiIndex:
    days = pd.to_datetime(rows["target_day"]).dt.normalize() - pd.Timedelta(days=back)
    return pd.MultiIndex.from_arrays([rows["monitor"].astype(str).to_numpy(), days.to_numpy()])


def key_index(inputs: pd.DataFrame) -> pd.MultiIndex:
    """Each `inputs` row's (monitor, day), in the table's order."""
    return _keys(inputs)


def windows(x: np.ndarray, index: pd.MultiIndex, rows: pd.DataFrame, n: int) -> np.ndarray:
    """Shape (rows, n, width + 1). Row r's step n-1-k holds the prepared inputs of its monitor's
    day k days before its own (`x[i]` belongs to `index[i]`), or zeros and the padded flag."""
    width = x.shape[1]
    out = np.zeros((len(rows), n, width + 1), dtype=np.float32)
    for back in range(n):
        at = index.get_indexer(_keys(rows, back))
        found = at >= 0
        step = n - 1 - back
        out[found, step, :width] = x[at[found]]
        out[~found, step, width] = 1.0
    return out


def _scaled(values: np.ndarray, mean: float, spread: float) -> np.ndarray:
    """Labels on the scale the net trains on: mean 0, spread 1 on the rows trained on."""
    scaled: np.ndarray = (values - mean) / spread
    return scaled


def _dense(prep: ColumnTransformer, inputs: pd.DataFrame) -> np.ndarray:
    """The prepared inputs as 32-bit numbers (the preparation's output is dense: its one-hot
    columns are a minority, under scikit-learn's sparse threshold)."""
    return np.asarray(prep.transform(inputs[list(FEATURES)]), dtype=np.float32)


def dilations(window: int) -> tuple[int, ...]:
    """The TCN's dilations, 1, 2, 4, …: the fewest blocks (at least one) whose reach covers
    `window` days."""
    out: list[int] = [1]
    while 1 + (KERNEL - 1) * sum(out) < window:
        out.append(2 ** len(out))
    return tuple(out)


@dataclass(eq=False)
class SequenceForecaster(ABC):
    """A CV forecaster: fits a fresh network on `train` and forecasts `valid`, both through
    windows read from `inputs`. It pickles, so tuning can run it in worker processes (D-075).
    `history` keeps each call's row counts and passes. Subclasses give the network."""

    NAME: ClassVar[str]
    inputs: pd.DataFrame
    _: KW_ONLY
    window: int
    max_epochs: int = MAX_EPOCHS
    patience: int = PATIENCE
    seed: int = SEED
    history: list[dict[str, int]] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if "label" in self.inputs.columns:
            raise ValueError(f"the {self.NAME}'s inputs must hold no label")
        if key_index(self.inputs).has_duplicates:
            raise ValueError(f"the {self.NAME}'s inputs hold a monitor's day twice")

    @abstractmethod
    def _network(self, width: int) -> Any:
        """A fresh network reading windows `width` values wide."""

    @property
    @abstractmethod
    def setting(self) -> dict[str, int]:
        """The tuned setting, as the grid names it."""

    def __call__(self, train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        return pd.Series(self.forecast(self.fit(train), valid), index=valid.index, dtype=float)

    def fit(self, train: pd.DataFrame) -> Fitted:
        """Fit on `train`: find the pass count on its last year, then refit on all of it."""
        import torch  # noqa: PLC0415

        torch.set_num_threads(THREADS)
        torch.use_deterministic_algorithms(True)
        years = pd.to_datetime(train["target_day"]).dt.year
        last = int(years.max())
        fit, stop = train[years < last], train[years == last]
        if fit.empty:
            raise TooLittleHistoryError(f"too_little_history: {last}")
        _, best, stopped = self._train(fit, stop=stop, epochs=self.max_epochs)
        if best == 0:
            raise NoFiniteErrorError(f"no_finite_error: {last}")
        model, _, _ = self._train(train, stop=None, epochs=best)
        self.history.append(
            {
                "fit_rows": len(fit),
                "stop_rows": len(stop),
                "best_epoch": best,
                "stopped_after": stopped,
                "refit_rows": model.rows,
                "refit_epochs": model.passes,
            }
        )
        return model

    def _windows(self, x: np.ndarray, rows: pd.DataFrame) -> Any:
        import torch  # noqa: PLC0415

        return torch.from_numpy(windows(x, key_index(self.inputs), rows, self.window))

    def _train(
        self, rows: pd.DataFrame, *, stop: pd.DataFrame | None, epochs: int
    ) -> tuple[Fitted, int, int]:
        """Fit on `rows` for up to `epochs` passes. With `stop`, end after `patience` passes
        without a lower MAE on it. Returns the fitted model, the best pass (0 without `stop`,
        or if no pass gave a finite error) and the pass it ended after. The label is trained on
        scaled (mean 0, spread 1 on `rows`), as the inputs are, so the net needn't spend passes
        climbing to the label's level."""
        import torch  # noqa: PLC0415
        from torch import nn  # noqa: PLC0415

        prep = prepared().fit(rows[list(FEATURES)])
        x = _dense(prep, self.inputs)
        w = self._windows(x, rows)
        labels = rows["label"].to_numpy(float)
        mean, spread = float(labels.mean()), float(labels.std()) or 1.0
        y = torch.tensor(_scaled(labels, mean, spread).astype(np.float32))
        torch.manual_seed(self.seed)
        net = self._network(w.shape[2])
        opt = torch.optim.Adam(net.parameters(), lr=RATE)
        order = torch.Generator().manual_seed(self.seed)
        if stop is not None:
            w_stop = self._windows(x, stop)
            stop_labels = _scaled(stop["label"].to_numpy(float), mean, spread)
            y_stop = torch.tensor(stop_labels.astype(np.float32))
        watch, epoch = EarlyStop(self.patience), 0
        for epoch in range(1, epochs + 1):
            net.train()
            batches = torch.randperm(len(y), generator=order).split(BATCH)  # type: ignore[no-untyped-call]
            for idx in batches:
                opt.zero_grad()
                loss = nn.functional.mse_loss(net(w[idx]), y[idx])
                loss.backward()  # type: ignore[no-untyped-call]
                opt.step()
            if stop is None:
                continue
            net.eval()
            with torch.no_grad():
                mae = float(nn.functional.l1_loss(net(w_stop), y_stop))
            if watch.stop(epoch, mae):
                break
        return Fitted(net, prep, x, mean, spread, len(rows), epoch), watch.best, epoch

    def forecast(self, model: Fitted, rows: pd.DataFrame) -> np.ndarray:
        """The fitted model's forecasts for `rows`, in their order."""
        return _run_net(model.net, self._windows(model.x, rows), model.mean, model.spread)


@dataclass(eq=False, kw_only=True)
class LSTMForecaster(SequenceForecaster):
    """One LSTM layer of `hidden` units (D-075)."""

    NAME = "LSTM"
    hidden: int

    def _network(self, width: int) -> Any:
        return _net(width, self.hidden)

    @property
    def setting(self) -> dict[str, int]:
        return {"window": self.window, "hidden": self.hidden}


@dataclass(eq=False, kw_only=True)
class TCNForecaster(SequenceForecaster):
    """A TCN of `channels` filters per block, reaching back over its window (D-076)."""

    NAME = "TCN"
    channels: int

    def _network(self, width: int) -> Any:
        return _tcn(width, self.channels, self.window)

    @property
    def setting(self) -> dict[str, int]:
        return {"window": self.window, "channels": self.channels}


@dataclass(frozen=True)
class Fitted:
    """A trained net with what forecasting needs (the fitted preparation, the prepared inputs,
    the label's scale) and what it was trained on (rows, passes)."""

    net: Any
    prep: ColumnTransformer
    x: np.ndarray
    mean: float
    spread: float
    rows: int
    passes: int


def _net(width: int, hidden: int) -> Any:
    """One LSTM layer, dropout on its last output, then a single forecast."""
    from torch import nn  # noqa: PLC0415

    class Net(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.lstm = nn.LSTM(width, hidden, batch_first=True)
            self.drop = nn.Dropout(DROPOUT)
            self.head = nn.Linear(hidden, 1)

        def forward(self, w: Any) -> Any:
            out, _ = self.lstm(w)
            return self.head(self.drop(out[:, -1])).squeeze(-1)

    return Net()


def _tcn(width: int, channels: int, window: int) -> Any:
    """Causal dilated blocks over the window, dropout on the last day's output, then a single
    forecast. Each block: one filter layer (left-padded, so a position reads only itself and
    earlier ones), ReLU, plus its input (a 1x1 filter where the widths differ), ReLU."""
    from torch import nn  # noqa: PLC0415

    class Block(nn.Module):
        def __init__(self, width_in: int, dilation: int) -> None:
            super().__init__()
            self.pad = (KERNEL - 1) * dilation
            self.conv = nn.Conv1d(width_in, channels, KERNEL, dilation=dilation)
            self.skip = nn.Conv1d(width_in, channels, 1) if width_in != channels else None

        def forward(self, x: Any) -> Any:
            out = nn.functional.relu(self.conv(nn.functional.pad(x, (self.pad, 0))))
            return nn.functional.relu(out + (x if self.skip is None else self.skip(x)))

    class Net(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            widths = [width] + [channels] * (len(dilations(window)) - 1)
            self.blocks = nn.Sequential(
                *(Block(w, d) for w, d in zip(widths, dilations(window), strict=True))
            )
            self.drop = nn.Dropout(DROPOUT)
            self.head = nn.Linear(channels, 1)

        def forward(self, w: Any) -> Any:
            out = self.blocks(w.transpose(1, 2))
            return self.head(self.drop(out[:, :, -1])).squeeze(-1)

    return Net()


def _run_net(net: Any, w: Any, mean: float, spread: float) -> np.ndarray:
    import torch  # noqa: PLC0415

    net.eval()
    with torch.no_grad():
        parts = [net(chunk).numpy() for chunk in w.split(PREDICT_CHUNK)]
    out: np.ndarray = np.concatenate(parts).astype(float) * spread + mean
    return out


NETWORKS: dict[str, Any] = {
    "LSTM": lambda width, s: _net(width, s["hidden"]),
    "TCN": lambda width, s: _tcn(width, s["channels"], s["window"]),
}


@dataclass(frozen=True)
class Served:
    """A model read from its file: forecasts rows from the inputs it is given."""

    model: str
    setting: dict[str, int]
    net: Any
    prep: ColumnTransformer
    mean: float
    spread: float

    def forecast(self, inputs: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray:
        """Forecasts for `rows`, in their order, each from its window of days in `inputs`."""
        import torch  # noqa: PLC0415

        torch.set_num_threads(THREADS)
        w = windows(_dense(self.prep, inputs), key_index(inputs), rows, self.setting["window"])
        return _run_net(self.net, torch.from_numpy(w), self.mean, self.spread)


def model_file(model: SequenceForecaster, fitted: Fitted) -> bytes:
    """The fitted model as one zip: weights, preparation and `meta.json`."""
    import torch  # noqa: PLC0415

    weights = io.BytesIO()
    torch.save(fitted.net.state_dict(), weights)
    meta = {
        "model": model.NAME,
        "setting": model.setting,
        "features": list(FEATURES),
        "width": int(fitted.x.shape[1]) + 1,
        "mean": fitted.mean,
        "spread": fitted.spread,
        "rows": fitted.rows,
        "passes": fitted.passes,
    }
    parts = {
        "meta.json": json.dumps(meta, indent=1, sort_keys=True).encode(),
        "prep.pkl": pickle.dumps(fitted.prep),
        "weights.pt": weights.getvalue(),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(zipfile.ZipInfo(name), data)
    return out.getvalue()


def load_model_file(data: bytes) -> Served:
    """A model file read back; refused if made for other features or an unknown model. The
    bytes are checked against the pointer's sha256 before this runs (D-066)."""
    import torch  # noqa: PLC0415

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        meta = json.loads(z.read("meta.json"))
        if meta["features"] != list(FEATURES):
            raise ValueError("the model file's features differ from this code's")
        if meta["model"] not in NETWORKS:
            raise ValueError(f"the model file's model is unknown: {meta['model']}")
        prep = pickle.loads(z.read("prep.pkl"))  # noqa: S301  (our own file, sha256-checked, D-066)
        state = torch.load(io.BytesIO(z.read("weights.pt")), weights_only=True)
    net = NETWORKS[meta["model"]](meta["width"], meta["setting"])
    net.load_state_dict(state)
    return Served(meta["model"], meta["setting"], net, prep, meta["mean"], meta["spread"])
