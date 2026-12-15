"""The drift reference's command line (#335): `python -m airwatch.monitoring.drift_reference`.

- A run uploads nothing unless `--apply`; with it, the reference lands in the private bucket
  only, under its one key.
- `--record` writes the local record file and nothing else: no AWS session starts.
- `--record` and `--apply` can't be given together.

The source table and the record file are swapped for files in a temporary folder; `build` and
the frozen sha are swapped so a small table stands in. The real `upload` runs against moto
(tests/unit/edges.py).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from airwatch import logutil
from airwatch.monitoring import drift_reference as ref
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    FakeAws,
    fake_aws,
    settings,
    use_settings,
)

SOURCE_TABLE = pd.DataFrame({"target_day": [date(2024, 1, 1)], "x": [1.5]})
REFERENCE = pd.DataFrame({"target_day": [date(2024, 1, 1)], "x": [2.5]})
DATA = ref.encode(REFERENCE)


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakeAws]:
    monkeypatch.setattr(logutil, "configure", lambda: None)
    use_settings(monkeypatch, settings())
    source = tmp_path / ref.SOURCE.name
    SOURCE_TABLE.to_parquet(source, index=False)
    monkeypatch.setattr(ref, "SOURCE", source)
    monkeypatch.setattr(ref, "RECORD_FILE", tmp_path / ref.RECORD_FILE.name)
    monkeypatch.setattr(ref, "build", _built)
    monkeypatch.setattr(ref, "frozen_sha", lambda: ref.digest(DATA))
    with fake_aws(monkeypatch) as fake:
        yield fake


def _built(table: pd.DataFrame) -> pd.DataFrame:
    pd.testing.assert_frame_equal(table, SOURCE_TABLE)
    return REFERENCE


def test_a_run_uploads_nothing_unless_apply(aws: FakeAws, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=ref.log.name):
        assert ref.main([]) == 0
    assert aws.objects(PRIVATE_BUCKET) == {}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert [r.getMessage() for r in caplog.records] == [f"{ref.REFERENCE_KEY}: would upload"]


def test_apply_uploads_the_reference_to_the_private_bucket(
    aws: FakeAws, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=ref.log.name):
        assert ref.main(["--apply"]) == 0
    assert aws.objects(PRIVATE_BUCKET) == {ref.REFERENCE_KEY: DATA}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]
    assert [r.getMessage() for r in caplog.records] == [f"{ref.REFERENCE_KEY}: uploaded"]


def test_record_writes_the_local_file_only(
    aws: FakeAws, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    asked: list[tuple[Any, ...]] = []
    record = {"sha256": "abc", "rows": 1, "days": 1}

    def record_for(*args: Any) -> dict[str, Any]:
        asked.append(args)
        return record

    monkeypatch.setattr(ref, "record_for", record_for)
    with caplog.at_level(logging.INFO, logger=ref.log.name):
        assert ref.main(["--record"]) == 0
    assert [r.getMessage() for r in caplog.records] == [
        f"wrote {ref.RECORD_FILE.name}: 1 rows, 1 days"
    ]
    assert ref.RECORD_FILE.read_bytes() == (json.dumps(record, indent=2) + "\n").encode("utf-8")
    [(source_sha, data, reference)] = asked
    assert source_sha == ref.digest(ref.SOURCE.read_bytes())
    assert data == DATA
    pd.testing.assert_frame_equal(reference, REFERENCE)
    assert aws.sessions == []
    assert aws.objects(PRIVATE_BUCKET) == {}


def test_record_and_apply_together_are_refused(
    aws: FakeAws, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        ref.main(["--record", "--apply"])
    assert stopped.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err
    assert not ref.RECORD_FILE.exists()
    assert aws.sessions == []
