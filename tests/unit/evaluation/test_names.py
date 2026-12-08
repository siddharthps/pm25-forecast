"""The forecasters' display names (#208): one map, one entry per model variant and baseline.

Every key the code can put in `results.json` or chart 1 (the variants ranked by D-010's rule
and the baselines, CAMS included) has a prose name for sentences and a short one for chart
labels. Neither is the bare key, and no two forecasters share a name.
"""

import json
from pathlib import Path

import pytest

from airwatch.evaluation.names import DESCRIPTIONS, FORMS, NAMES, describe, display
from airwatch.training.baselines import WITH_CAMS
from airwatch.training.selection import SIMPLICITY


def test_every_forecaster_has_exactly_one_entry() -> None:
    assert sorted(NAMES) == sorted({*SIMPLICITY, *WITH_CAMS})


@pytest.mark.parametrize("form", FORMS)
def test_each_form_is_set_never_the_bare_key_and_never_shared(form: str) -> None:
    shown = {key: display(key, form) for key in NAMES}
    for key, name in shown.items():
        assert name == name.strip()
        assert name
        assert name != key
    assert len(set(shown.values())) == len(shown)


def test_every_forecaster_in_chart_ones_data_has_a_name() -> None:
    root = Path(__file__).resolve().parents[3]
    data = json.loads((root / "results" / "chart_models.json").read_text(encoding="utf-8"))
    keys = {bar["forecaster"] for panel in data["panels"] for bar in panel["bars"]}
    keys |= {p["test"]["forecaster"] for p in data["panels"] if "test" in p} - {None}
    assert keys
    assert keys <= set(NAMES)


def test_the_headline_reads_as_the_issue_asked() -> None:
    assert display("tcn") == "a temporal convolutional network (TCN)"
    assert display("tcn", "short") == "TCN"


def test_persistence_is_named_for_the_last_full_day() -> None:
    assert display("persistence") == "persistence (tomorrow like the last full day)"


def test_an_unknown_forecaster_is_refused_by_name() -> None:
    with pytest.raises(ValueError, match=r"^unknown_forecaster: gru$"):
        display("gru")


def test_each_daily_forecaster_has_a_name_and_its_own_description() -> None:
    assert sorted(DESCRIPTIONS) == ["lstm", "persistence", "tcn"]
    assert set(DESCRIPTIONS) <= set(NAMES)
    shown = [describe(key) for key in DESCRIPTIONS]
    for text in shown:
        assert text == text.strip()
        assert text
        assert not text.endswith(".")
    assert len(set(shown)) == len(shown)


def test_persistence_is_described_as_the_page_always_said() -> None:
    assert describe("persistence") == (
        "each monitor's forecast is its average PM2.5 over the last complete day, "
        "the standard baseline that better models must beat"
    )


def test_a_forecaster_the_daily_run_cannot_issue_has_no_description() -> None:
    with pytest.raises(ValueError, match=r"^not_a_daily_forecaster: ridge$"):
        describe("ridge")


def test_an_unknown_form_is_refused_by_name() -> None:
    with pytest.raises(ValueError, match=r"^unknown_form: long$"):
        display("tcn", "long")
