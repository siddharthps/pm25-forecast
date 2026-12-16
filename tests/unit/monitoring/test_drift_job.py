"""The weekly drift job around the check (#234; D-040, D-055, D-088): its day, edges and minutes.

- The run day is the issue zone's date of the run (America/Chicago), whatever the PC's zone.
- The frozen reference and thresholds are read; a missing reference fails the run by name.
- The run's minutes are filed once, even when a step fails, before the failure is re-raised;
  a run without a Prefect run ID (a local dry run) files none.
- A failure in someone else's code names only the run day and the error's type.
- A dry run writes nothing but the minutes.
"""

import logging
from collections.abc import Mapping
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from airwatch.config import Settings
from airwatch.monitoring import compute, drift, drift_job, drift_reference, weekly
from airwatch.monitoring.drift import DriftRuleError
from tests.process_zone import process_zone
from tests.unit.forecast.fakes import MemoryStore, feature_rows, keep_days

RUN = "0f8c2a5e-6a3b-4b9e-9a51-3d2f0c7e1b44"
SITES = ("040130019", "040134003")
MONDAY_7AM_CHICAGO = datetime(2026, 12, 14, 13, 0, tzinfo=UTC)
SCHEDULED = MONDAY_7AM_CHICAGO
RUN_DAY = date(2026, 12, 14)


def _quiet(
    _reference: pd.DataFrame, _current: pd.DataFrame, _thresholds: Mapping[str, float]
) -> weekly.Built:
    return weekly.Built(
        distances=dict.fromkeys(drift.DRIFT_COLUMNS, 0.0), drift_count=0, html=b"<html></html>"
    )


def _private(days: int = 28) -> tuple[MemoryStore, str]:
    store = MemoryStore()
    keep_days(store, [RUN_DAY - timedelta(days=back) for back in range(days)], SITES)
    reference = drift.complete_rows(feature_rows([date(2024, 12, 1)], SITES))
    data = drift_reference.encode(reference[["target_day", *drift.DRIFT_COLUMNS]])
    store.put(drift_reference.REFERENCE_KEY, data)
    return store, drift_reference.digest(data)


def _job(  # noqa: PLR0913  (the job's edges and context, each a test's knob)
    private: MemoryStore,
    sha: str,
    *,
    publish: bool = True,
    at: datetime = SCHEDULED + timedelta(minutes=3),
    run_id: str | None = RUN,
    build: weekly.Build = _quiet,
    public: MemoryStore | None = None,
) -> drift_job.DriftOutcome:
    return drift_job.drift_job(
        Settings(),
        run_id=run_id,
        scheduled_start=SCHEDULED,
        publish=publish,
        stores=(private, public if public is not None else MemoryStore()),
        now=lambda: at,
        build=build,
        reference_sha=sha,
    )


def _ledger(store: MemoryStore) -> list[str]:
    return store.list_keys(compute.PREFIX)


def test_a_scheduled_run_records_publishes_and_files_its_minutes() -> None:
    private, sha = _private()
    public = MemoryStore()
    out = _job(private, sha, public=public)
    assert out.weekly.summary["run_day"] == RUN_DAY.isoformat()
    assert weekly.summary_key(RUN_DAY) in private.objects
    assert weekly.PUBLIC_KEY in public.objects
    assert _ledger(private) == [compute.entry_key(RUN, SCHEDULED + timedelta(minutes=3))]
    assert out.usage is not None
    assert out.usage.minutes == 3 + compute.TEARDOWN_PAD_MIN


@pytest.mark.parametrize("zone", [None, "UTC", "Asia/Tokyo", "America/Los_Angeles"])
def test_the_run_day_is_the_issue_zones_date_whatever_the_process_zone(zone: str | None) -> None:
    """05:30 UTC Monday is still Sunday in Chicago: the week ends on Sunday."""
    private, sha = _private(40)
    late_sunday = datetime(2026, 12, 14, 5, 30, tzinfo=UTC)
    with process_zone(zone) if zone else nullcontext():
        out = _job(private, sha, at=late_sunday, publish=False)
    assert out.weekly.summary["run_day"] == "2026-12-13"


def test_a_given_run_day_is_used() -> None:
    private, sha = _private(40)
    out = drift_job.drift_job(
        Settings(),
        run_id=None,
        scheduled_start=SCHEDULED,
        publish=False,
        run_day=date(2026, 12, 7),
        stores=(private, MemoryStore()),
        now=lambda: SCHEDULED,
        build=_quiet,
        reference_sha=sha,
    )
    assert out.weekly.summary["run_day"] == "2026-12-07"


def test_a_dry_run_writes_nothing_but_the_minutes() -> None:
    private, sha = _private()
    before = dict(private.objects)
    public = MemoryStore()
    _job(private, sha, publish=False, public=public)
    added = set(private.objects) - set(before)
    assert added == set(_ledger(private))
    assert len(added) == 1
    assert public.objects == {}


def test_a_run_without_a_run_id_files_no_minutes() -> None:
    private, sha = _private()
    out = _job(private, sha, publish=False, run_id=None)
    assert _ledger(private) == []
    assert out.usage is None


def test_a_missing_reference_fails_by_name_and_still_files_the_minutes() -> None:
    private, sha = _private()
    del private.objects[drift_reference.REFERENCE_KEY]
    with pytest.raises(DriftRuleError, match="drift reference is missing"):
        _job(private, sha)
    assert len(_ledger(private)) == 1


def test_a_changed_reference_fails() -> None:
    private, _sha = _private()
    with pytest.raises(DriftRuleError, match="isn't the frozen one"):
        _job(private, "0" * 64)


def test_the_committed_reference_hash_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def load(_store: object, *, sha: str) -> pd.DataFrame:
        seen.append(sha)
        raise DriftRuleError("stop")

    monkeypatch.setattr(drift_reference, "load_reference", load)
    private, _sha = _private()
    with pytest.raises(DriftRuleError, match="stop"):
        drift_job.drift_job(
            Settings(),
            run_id=RUN,
            scheduled_start=SCHEDULED,
            publish=False,
            stores=(private, MemoryStore()),
            now=lambda: SCHEDULED,
            build=_quiet,
        )
    assert seen == [drift_reference.frozen_sha()]


def test_someone_elses_failure_names_only_the_day_and_type() -> None:
    def broken(*_args: object) -> weekly.Built:
        raise ValueError("a cell value 12.3 and s3://bucket/key")

    private, sha = _private()
    with pytest.raises(drift_job.DriftJobFailedError) as caught:
        _job(private, sha, build=broken)
    assert str(caught.value) == "2026-12-14: weekly drift failed: ValueError"
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__
    assert len(_ledger(private)) == 1


def test_a_rerun_files_its_minutes_once() -> None:
    private, sha = _private()
    _job(private, sha)
    _job(private, sha, at=SCHEDULED + timedelta(minutes=9))
    assert len(_ledger(private)) == 1


def test_the_log_says_counts_never_values(caplog: pytest.LogCaptureFixture) -> None:
    private, sha = _private()
    with caplog.at_level(logging.INFO, logger="airwatch"):
        _job(private, sha)
    lines = [r.getMessage() for r in caplog.records]
    assert "drift 2026-12-14: scored, 28 of 28 days, 0 of 17 columns drifted, no flag" in lines
    assert any(line.startswith("compute: this run about 4 min") for line in lines)


def test_a_flag_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    def one(
        _reference: pd.DataFrame, _current: pd.DataFrame, _thresholds: Mapping[str, float]
    ) -> weekly.Built:
        distances = dict.fromkeys(drift.DRIFT_COLUMNS, 0.0) | {"temp_mean": 1e9}
        return weekly.Built(distances=distances, drift_count=1, html=b"<html></html>")

    private, sha = _private()
    with caplog.at_level(logging.INFO, logger="airwatch"):
        _job(private, sha, build=one)
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.getMessage() == (
        "drift 2026-12-14: scored, 28 of 28 days, 1 of 17 columns drifted (temp_mean), FLAG"
    )


def test_a_short_window_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    private, sha = _private(5)
    with caplog.at_level(logging.INFO, logger="airwatch"):
        _job(private, sha)
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.getMessage() == (
        f"drift 2026-12-14: short, 5 of 28 days (needs {drift.MIN_DAYS}); not scored"
    )


def test_every_drifted_column_is_named_in_the_warning(caplog: pytest.LogCaptureFixture) -> None:
    def two(
        _reference: pd.DataFrame, _current: pd.DataFrame, _thresholds: Mapping[str, float]
    ) -> weekly.Built:
        distances = dict.fromkeys(drift.DRIFT_COLUMNS, 0.0) | {"temp_mean": 1e9, "rh_mean": 1e9}
        return weekly.Built(distances=distances, drift_count=2, html=b"<html></html>")

    private, sha = _private()
    with caplog.at_level(logging.WARNING, logger="airwatch"):
        _job(private, sha, build=two)
    [warning] = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.endswith("2 of 17 columns drifted (temp_mean, rh_mean), FLAG")


def test_a_failure_before_the_day_is_known_names_only_the_type() -> None:
    def broken_clock() -> datetime:
        raise RuntimeError("clock")

    with pytest.raises(drift_job.DriftJobFailedError, match=r"^weekly drift failed: RuntimeError$"):
        drift_job.drift_job(
            Settings(),
            run_id=RUN,
            scheduled_start=SCHEDULED,
            publish=False,
            stores=(MemoryStore(), MemoryStore()),
            now=broken_clock,
            build=_quiet,
        )


def _local(  # noqa: PLR0913  (the local save's knobs)
    private: MemoryStore,
    sha: str,
    path: Path,
    *,
    publish: bool = False,
    build: weekly.Build = _quiet,
    public: MemoryStore | None = None,
) -> drift_job.DriftOutcome:
    return drift_job.drift_job(
        Settings(),
        run_id=None,
        scheduled_start=SCHEDULED,
        publish=publish,
        stores=(private, public if public is not None else MemoryStore()),
        now=lambda: SCHEDULED + timedelta(minutes=3),
        build=build,
        reference_sha=sha,
        html_path=path,
    )


def _never(*_args: object) -> weekly.Built:
    raise AssertionError("built a report for a refused path")


def test_a_local_save_writes_the_built_report_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    private, sha = _private()
    before = dict(private.objects)
    public = MemoryStore()
    _local(private, sha, Path("data/reports/drift/first.html"), public=public)
    assert (tmp_path / "data/reports/drift/first.html").read_bytes() == b"<html></html>"
    assert private.objects == before
    assert public.objects == {}
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["first.html"]


@pytest.mark.parametrize(
    ("path", "publish", "message"),
    [
        ("data/r.html", True, "--html: only with a dry run"),
        ("data/r.htm", False, "--html: must end in .html"),
        ("r.html", False, "--html: must be inside data/"),
        ("data/../r.html", False, "--html: must be inside data/"),
        ("data", False, "--html: must end in .html"),
    ],
)
def test_a_refused_path_fails_before_any_work(
    path: str, publish: bool, message: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    private, sha = _private()
    before = dict(private.objects)
    with pytest.raises(drift_job.DriftHtmlError) as caught:
        _local(private, sha, Path(path), publish=publish, build=_never)
    assert str(caught.value) == message
    assert private.objects == before
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_an_absolute_path_outside_data_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    private, sha = _private()
    with pytest.raises(drift_job.DriftHtmlError, match=r"^--html: must be inside data/$"):
        _local(private, sha, tmp_path.parent / "r.html", build=_never)


def test_an_absolute_path_inside_data_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    private, sha = _private()
    _local(private, sha, tmp_path / "data" / "r.html")
    assert (tmp_path / "data" / "r.html").read_bytes() == b"<html></html>"


def test_a_save_into_an_existing_folder_logs_its_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data/reports/drift").mkdir(parents=True)
    (tmp_path / "data/reports/drift/older.html").write_bytes(b"kept")
    private, sha = _private()
    with caplog.at_level(logging.INFO, logger="airwatch"):
        _local(private, sha, Path("data/reports/drift/second.html"))
    assert (tmp_path / "data/reports/drift/second.html").read_bytes() == b"<html></html>"
    assert (tmp_path / "data/reports/drift/older.html").read_bytes() == b"kept"
    lines = [r.getMessage() for r in caplog.records]
    assert "drift 2026-12-14: report saved locally (13 bytes)" in lines


def test_an_existing_file_is_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/r.html").write_bytes(b"kept")
    private, sha = _private()
    with pytest.raises(drift_job.DriftHtmlError) as caught:
        _local(private, sha, Path("data/r.html"), build=_never)
    assert str(caught.value) == f"--html: {Path('data/r.html')} already exists"
    assert (tmp_path / "data/r.html").read_bytes() == b"kept"


def test_a_short_week_builds_no_report_to_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    private, sha = _private(5)
    with pytest.raises(drift_job.DriftHtmlError) as caught:
        _local(private, sha, Path("data/r.html"))
    assert str(caught.value) == "--html: 2026-12-14 is short; no report was built"
    assert not (tmp_path / "data/r.html").exists()


def test_a_recorded_week_builds_no_report_to_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    private, sha = _private()
    _job(private, sha)
    with pytest.raises(drift_job.DriftHtmlError) as caught:
        _local(private, sha, Path("data/r.html"), build=_never)
    assert str(caught.value) == (
        "--html: 2026-12-14 is already recorded; its report is in the private bucket"
    )
    assert not (tmp_path / "data/r.html").exists()


def test_with_no_stores_given_the_job_builds_the_real_pair_from_its_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scheduled run passes no stores; every other test does (#350)."""
    private, sha = _private()
    public = MemoryStore()
    settings = Settings()
    built: list[Settings] = []

    def real_stores(given: Settings) -> tuple[MemoryStore, MemoryStore]:
        built.append(given)
        return private, public

    monkeypatch.setattr(drift_job, "_real_stores", real_stores)
    drift_job.drift_job(
        settings,
        run_id=RUN,
        scheduled_start=SCHEDULED,
        publish=True,
        now=lambda: SCHEDULED + timedelta(minutes=3),
        build=_quiet,
        reference_sha=sha,
    )
    assert len(built) == 1
    assert built[0] is settings
    assert weekly.summary_key(RUN_DAY) in private.objects
    assert weekly.PUBLIC_KEY in public.objects


def test_with_stores_given_the_job_builds_no_real_one(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_: Settings) -> tuple[MemoryStore, MemoryStore]:
        raise AssertionError("real stores built although stores were given")

    monkeypatch.setattr(drift_job, "_real_stores", refuse)
    private, sha = _private()
    out = _job(private, sha)
    assert out.weekly.summary["run_day"] == RUN_DAY.isoformat()
