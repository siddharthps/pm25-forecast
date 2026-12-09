"""The drift rule's frozen reference (#234, T24; D-086, D-088).

- It holds exactly the calibration's reference rows: development days only (no 2025 row,
  D-008), every numeric input present, the drift columns and the day, nothing else.
- The weekly job reads it only if its bytes hash to the committed sha256; a missing or changed
  file is refused by name, never a crash that hides it.
- The committed record is tied to the calibration: same source table, by its sha256.
- The upload is a dry run unless applied, writes once, and refuses bytes that aren't the
  committed ones.
"""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from airwatch.monitoring import drift, drift_reference
from airwatch.monitoring.drift import DriftRuleError
from tests.unit.forecast.fakes import MemoryStore

SITES = ("040130019", "040134003")


def _table(days: list[date]) -> pd.DataFrame:
    rows = []
    for k, day in enumerate(days):
        for site in SITES:
            row: dict[str, object] = dict.fromkeys(drift.DRIFT_NUMERIC, float(k))
            row |= {"target_day": day, "monitor": site, "site_id": site, "day_of_week": 1}
            rows.append(row)
    table = pd.DataFrame(rows)
    table["monitor"] = pd.Categorical(table["monitor"], categories=sorted(SITES))
    return table


def test_the_reference_holds_development_days_only() -> None:
    table = _table([date(2024, 12, 30), date(2024, 12, 31), date(2025, 1, 1), date(2025, 6, 1)])
    ref = drift_reference.build(table)
    assert sorted(set(ref["target_day"])) == [date(2024, 12, 30), date(2024, 12, 31)]


def test_the_reference_drops_rows_missing_a_numeric_input() -> None:
    table = _table([date(2020, 1, 1), date(2020, 1, 2)])
    table.loc[0, "temp_mean"] = np.nan
    ref = drift_reference.build(table)
    assert len(ref) == len(table) - 1
    assert not ref[list(drift.DRIFT_NUMERIC)].isna().any().any()


def test_the_reference_keeps_only_the_day_and_the_drift_columns() -> None:
    ref = drift_reference.build(_table([date(2020, 1, 1)]))
    assert list(ref.columns) == ["target_day", *drift.DRIFT_COLUMNS]


def test_encoding_is_repeatable_and_round_trips() -> None:
    ref = drift_reference.build(_table([date(2020, 1, 1), date(2020, 1, 2)]))
    data = drift_reference.encode(ref)
    assert drift_reference.encode(ref) == data
    pd.testing.assert_frame_equal(drift_reference.decode(data), ref)


def _stored(ref: pd.DataFrame) -> tuple[MemoryStore, str]:
    store = MemoryStore()
    data = drift_reference.encode(ref)
    store.put(drift_reference.REFERENCE_KEY, data)
    return store, drift_reference.digest(data)


def test_the_frozen_reference_loads() -> None:
    ref = drift_reference.build(_table([date(2020, 1, 1), date(2020, 1, 2)]))
    store, sha = _stored(ref)
    pd.testing.assert_frame_equal(drift_reference.load_reference(store, sha=sha), ref)


def test_a_missing_reference_is_refused_by_name() -> None:
    with pytest.raises(DriftRuleError, match="drift reference is missing"):
        drift_reference.load_reference(MemoryStore(), sha="0" * 64)


def test_a_changed_reference_is_refused() -> None:
    ref = drift_reference.build(_table([date(2020, 1, 1)]))
    store, sha = _stored(ref)
    store.put(drift_reference.REFERENCE_KEY, store.objects[drift_reference.REFERENCE_KEY] + b" ")
    with pytest.raises(DriftRuleError, match="isn't the frozen one"):
        drift_reference.load_reference(store, sha=sha)


def test_the_reference_lives_where_the_pipeline_may_only_read() -> None:
    """models/ is read-only for the pipeline role (infra/iam.tf, D-066): a run can't change it."""
    assert drift_reference.REFERENCE_KEY.startswith("models/")


def test_the_committed_record_comes_from_the_calibrations_table() -> None:
    record = json.loads(drift_reference.RECORD_FILE.read_text(encoding="utf-8"))
    thresholds = json.loads(drift.THRESHOLDS_FILE.read_text(encoding="utf-8"))
    name = drift_reference.SOURCE.name
    assert record["source"] == {name: thresholds["inputs"][name]}
    assert record["key"] == drift_reference.REFERENCE_KEY
    assert len(record["sha256"]) == 64
    assert record["rows"] > 0
    assert drift_reference.frozen_sha() == record["sha256"]


def test_the_record_refuses_a_source_the_thresholds_werent_built_on() -> None:
    ref = drift_reference.build(_table([date(2020, 1, 1)]))
    with pytest.raises(DriftRuleError, match="not the table the thresholds"):
        drift_reference.record_for("0" * 64, drift_reference.encode(ref), ref)


def test_the_record_names_its_source_hash_rows_and_days() -> None:
    ref = drift_reference.build(_table([date(2020, 1, 1), date(2020, 1, 2)]))
    data = drift_reference.encode(ref)
    source_sha = drift_reference.frozen_source_sha()
    record = drift_reference.record_for(source_sha, data, ref)
    assert record == {
        "decision": "D-088",
        "made_by": "python -m airwatch.monitoring.drift_reference --record",
        "key": drift_reference.REFERENCE_KEY,
        "source": {drift_reference.SOURCE.name: source_sha},
        "sha256": drift_reference.digest(data),
        "rows": 4,
        "days": 2,
    }


def test_an_upload_is_a_dry_run_unless_applied() -> None:
    store = MemoryStore()
    data = b"reference bytes"
    sha = drift_reference.digest(data)
    assert drift_reference.upload(store, data, sha=sha, apply=False) == "would upload"
    assert store.objects == {}


def test_an_applied_upload_writes_once() -> None:
    store = MemoryStore()
    data = b"reference bytes"
    sha = drift_reference.digest(data)
    assert drift_reference.upload(store, data, sha=sha, apply=True) == "uploaded"
    assert store.objects == {drift_reference.REFERENCE_KEY: data}
    assert drift_reference.upload(store, data, sha=sha, apply=True) == "already there"


def test_an_upload_refuses_bytes_that_arent_the_committed_ones() -> None:
    store = MemoryStore()
    message = r"^the reference built here isn't the frozen one \(drift_reference\.json\)$"
    with pytest.raises(DriftRuleError, match=message):
        drift_reference.upload(store, b"other", sha=drift_reference.digest(b"ref"), apply=True)
    assert store.objects == {}


def test_an_upload_refuses_a_different_stored_reference() -> None:
    store = MemoryStore()
    store.put(drift_reference.REFERENCE_KEY, b"older")
    data = b"reference bytes"
    with pytest.raises(DriftRuleError, match="a different reference"):
        drift_reference.upload(store, data, sha=drift_reference.digest(data), apply=False)


def test_the_frozen_source_is_the_calibrations_table() -> None:
    expected = "ce8c11e2730ccf96aafeee1de3855bf48dfb0a1aa6c20fe7f657ca00d3aa6fe0"
    assert drift_reference.frozen_source_sha() == expected


class _Raced(MemoryStore):
    def create_if_absent(self, _key: str, _data: bytes) -> bool:
        return False


def test_an_upload_that_loses_a_race_is_refused_by_key() -> None:
    data = b"reference bytes"
    key = drift_reference.REFERENCE_KEY
    with pytest.raises(DriftRuleError, match=rf"^{key} was written by another run meanwhile$"):
        drift_reference.upload(_Raced(), data, sha=drift_reference.digest(data), apply=True)
