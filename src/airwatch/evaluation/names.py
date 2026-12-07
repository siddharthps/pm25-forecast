"""How the write-up names each forecaster (#208): one home for the page's macros and chart 1.

The code's keys (`tcn`, `forest`) are names for code, not readers. Each forecaster has a
`prose` name that reads in a sentence for any reader ("The forecaster is a temporal
convolutional network (TCN)") and a `short` one for a chart bar or a table cell (STYLE.md §
Words). The keys are the model variants D-010's rule ranks (`training.selection.SIMPLICITY`)
and the baselines (`training.baselines.WITH_CAMS`); a test keeps the three lists equal.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

__all__ = ["FORMS", "NAMES", "Form", "Name", "display"]

Form = Literal["prose", "short"]
FORMS: tuple[Form, ...] = ("prose", "short")


@dataclass(frozen=True)
class Name:
    prose: str
    short: str


NAMES: Mapping[str, Name] = MappingProxyType(
    {
        "ridge": Name("ridge regression", "Ridge"),
        "forest": Name("a random forest", "Random forest"),
        "xgboost": Name("XGBoost (gradient-boosted trees)", "XGBoost"),
        "lightgbm": Name("LightGBM (gradient-boosted trees)", "LightGBM"),
        "lstm": Name("a long short-term memory network (LSTM)", "LSTM"),
        "tcn": Name("a temporal convolutional network (TCN)", "TCN"),
        "persistence": Name("persistence (tomorrow like the last full day)", "Persistence"),
        "climatology": Name("climatology (the usual level for that date)", "Climatology"),
        "cams": Name("CAMS, a global physics forecast", "CAMS"),
    }
)


def display(key: str, form: str = "prose") -> str:
    """The name readers see for `key`; an unknown key or form is refused by name."""
    if form not in FORMS:
        raise ValueError(f"unknown_form: {form}")
    if key not in NAMES:
        raise ValueError(f"unknown_forecaster: {key}")
    name = NAMES[key]
    return name.prose if form == "prose" else name.short
