"""The registry's command line (#335): `python -m airwatch.training.registry`.

- `backup` and `promote` write nothing unless `--apply`; with it, they write to the private
  bucket only.
- `promote` refuses a run the logbook doesn't hold: exit 1, and nothing promoted.
- A missing command, model file, method or run id is refused (exit 2) before any AWS session.
- `promote` hands on the model file's bytes, the method, the run id and the UTC clock.

`airwatch.training.tracking` loads MLflow, so a stand-in module holds its two names here.
`promote` is swapped for a recorder; the real `backup_tracking` runs against moto
(tests/unit/edges.py).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from airwatch import logutil
from airwatch.training import registry
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    FakeAws,
    fake_aws,
    frozen_datetime,
    settings,
    use_settings,
)

NOW = datetime(2026, 12, 15, 13, tzinfo=UTC)
KNOWN_RUN = "a" * 32
POINTER = {"model_key": "models/registry/abc.bin"}

pytestmark = pytest.mark.usefixtures("db")


class Promoted:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, bytes, dict[str, Any]]] = []

    def __call__(self, store: Any, model: bytes, **kwargs: Any) -> registry.PromoteOutcome:
        self.calls.append((store, model, kwargs))
        if kwargs["apply"]:
            store.put("marker", b"private")
        return registry.PromoteOutcome(POINTER, applied=kwargs["apply"])


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "mlflow.db"
    path.write_bytes(b"the logbook")
    tracking = ModuleType("airwatch.training.tracking")
    tracking.DB_PATH = path  # type: ignore[attr-defined]
    tracking.run_exists = lambda at, run_id: at == path and run_id == KNOWN_RUN  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "airwatch.training.tracking", tracking)
    return path


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    monkeypatch.setattr(logutil, "configure", lambda: None)
    monkeypatch.setattr(registry, "datetime", frozen_datetime(NOW))
    use_settings(monkeypatch, settings())
    with fake_aws(monkeypatch) as fake:
        yield fake


@pytest.fixture
def promoted(monkeypatch: pytest.MonkeyPatch) -> Promoted:
    made = Promoted()
    monkeypatch.setattr(registry, "promote", made)
    return made


@pytest.fixture
def model(tmp_path: Path) -> Path:
    path = tmp_path / "tcn_final.bin"
    path.write_bytes(b"model bytes")
    return path


def _promote(model: Path, run_id: str, *extra: str) -> list[str]:
    return ["promote", "--model-file", str(model), "--method", "tcn", "--run-id", run_id, *extra]


def test_a_backup_writes_nothing_unless_apply(
    aws: FakeAws, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=registry.log.name):
        assert registry.main(["backup"]) == 0
    assert aws.objects(PRIVATE_BUCKET) == {}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert [r.getMessage() for r in caplog.records] == [f"backup dry run: {registry.BACKUP_KEY}"]


def test_an_applied_backup_goes_to_the_private_bucket(
    aws: FakeAws, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=registry.log.name):
        assert registry.main(["backup", "--apply"]) == 0
    assert aws.objects(PRIVATE_BUCKET) == {registry.BACKUP_KEY: b"the logbook"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]
    assert [r.getMessage() for r in caplog.records] == [f"backup written: {registry.BACKUP_KEY}"]


def test_a_promotion_is_a_dry_run_unless_apply(
    aws: FakeAws, promoted: Promoted, model: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=registry.log.name):
        assert registry.main(_promote(model, KNOWN_RUN)) == 0
    [(_, _, kwargs)] = promoted.calls
    assert kwargs["apply"] is False
    assert aws.objects(PRIVATE_BUCKET) == {}
    assert [r.getMessage() for r in caplog.records] == [
        f"promotion dry run: {POINTER['model_key']}"
    ]


def test_an_applied_promotion_writes_to_the_private_bucket(
    aws: FakeAws, promoted: Promoted, model: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=registry.log.name):
        assert registry.main(_promote(model, KNOWN_RUN, "--apply")) == 0
    [(_, data, kwargs)] = promoted.calls
    assert data == b"model bytes"
    assert {k: v for k, v in kwargs.items() if k != "now"} == {
        "method": "tcn",
        "mlflow_run_id": KNOWN_RUN,
        "apply": True,
    }
    assert kwargs["now"]() == NOW
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert [r.getMessage() for r in caplog.records] == [
        f"promotion written: {POINTER['model_key']}"
    ]


@pytest.mark.parametrize(
    ("argv", "missing"),
    [
        pytest.param([], "command", id="no-command"),
        pytest.param(
            ["promote", "--method", "tcn", "--run-id", KNOWN_RUN], "--model-file", id="no-model"
        ),
        pytest.param(
            ["promote", "--model-file", "m.bin", "--run-id", KNOWN_RUN], "--method", id="no-method"
        ),
        pytest.param(
            ["promote", "--model-file", "m.bin", "--method", "tcn"], "--run-id", id="no-run-id"
        ),
    ],
)
def test_a_missing_argument_is_refused_before_any_aws_session(
    aws: FakeAws,
    promoted: Promoted,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    missing: str,
) -> None:
    with pytest.raises(SystemExit) as stopped:
        registry.main(argv)
    assert stopped.value.code == 2
    assert f"the following arguments are required: {missing}" in capsys.readouterr().err
    assert aws.sessions == []
    assert promoted.calls == []


def test_a_run_missing_from_the_logbook_is_refused(
    aws: FakeAws,
    promoted: Promoted,
    model: Path,
    db: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=registry.log.name):
        assert registry.main(_promote(model, "b" * 32, "--apply")) == 1
    assert promoted.calls == []
    assert aws.objects(PRIVATE_BUCKET) == {}
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.ERROR, f"run_missing: the run is not in {db.as_posix()}")
    ]
