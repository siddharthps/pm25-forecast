"""The weekly drift job's own rules (#234, T24; D-086, D-088), with a fake report builder.

- The window is the kept rows of the 28 days ending on the run day, complete rows only.
- A short or empty window is saved and published as `short`; no report is built.
- Record before publish: the private summary (after its HTML) first, then the flag, then the
  public verdict; a failure at any step publishes nothing after it, and a rerun finishes it.
- A dry run writes nothing anywhere.
- One drifted column is a flag file, written once, holding column names and no value (#56).
- The report and the rule must agree, and every distance must be a number.
- The public verdict fits its schema, says preliminary, and never goes back a week.
"""

import json
import math
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
import pytest

from airwatch.features.daily import keep_rows
from airwatch.forecast.publish import PublishRefusedError, check_public
from airwatch.monitoring import drift, weekly
from airwatch.monitoring.drift import DriftRuleError
from tests.unit.forecast.fakes import MemoryStore, feature_rows, keep_days

RUN_DAY = date(2026, 12, 14)
AT = datetime(2026, 12, 14, 13, 0, tzinfo=UTC)
SITES = ("040130019", "040134003")
THRESHOLDS = dict.fromkeys(drift.DRIFT_COLUMNS, 0.5)


def _days(n: int, end: date = RUN_DAY) -> list[date]:
    return [end - timedelta(days=k) for k in range(n - 1, -1, -1)]


def _kept(store: MemoryStore, days: list[date], *, pm: float = 10.0) -> None:
    keep_days(store, days, SITES, pm=pm)


def _reference() -> pd.DataFrame:
    rows = feature_rows(_days(60, date(2024, 12, 31)), SITES)
    return drift.complete_rows(rows)[["target_day", *drift.DRIFT_COLUMNS]]


class FakeBuild:
    """The report as Evidently would give it: these distances, the rule's own count, HTML."""

    def __init__(self, distances: Mapping[str, float] | None = None, count: int | None = None):
        self.distances = dict(distances or dict.fromkeys(drift.DRIFT_COLUMNS, 0.1))
        self.count = count
        self.calls: list[tuple[pd.DataFrame, pd.DataFrame]] = []

    def __call__(
        self, reference: pd.DataFrame, current: pd.DataFrame, thresholds: Mapping[str, float]
    ) -> weekly.Built:
        self.calls.append((reference, current))
        count = self.count
        if count is None:
            count = len(drift.drifted(self.distances, thresholds))
        return weekly.Built(distances=self.distances, drift_count=count, html=b"<html>r</html>")


def _run(
    private: MemoryStore,
    public: MemoryStore,
    build: FakeBuild,
    *,
    write: bool = True,
    run_day: date = RUN_DAY,
) -> weekly.WeeklyOutcome:
    return weekly.run(
        private,
        public,
        run_day=run_day,
        reference=_reference(),
        thresholds=THRESHOLDS,
        build=build,
        written_at=AT,
        write=write,
    )


def _stores(days: int = 28) -> tuple[MemoryStore, MemoryStore]:
    private = MemoryStore()
    _kept(private, _days(days))
    return private, MemoryStore()


def _json(store: MemoryStore, key: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(store.objects[key])
    return data


def _drifting(*columns: str) -> dict[str, float]:
    return {c: (0.9 if c in columns else 0.1) for c in drift.DRIFT_COLUMNS}


def test_the_window_is_the_28_days_ending_on_the_run_day() -> None:
    private = MemoryStore()
    _kept(private, _days(40, RUN_DAY + timedelta(days=5)))
    window = weekly.window(private, RUN_DAY)
    assert sorted(set(window["target_day"])) == _days(28)


def test_the_window_drops_rows_missing_a_numeric_input() -> None:
    key_day = _days(28)[0]
    rows = feature_rows([key_day], SITES).assign(temp_mean=float("nan"))
    fresh = MemoryStore()
    keep_rows(fresh, key_day, rows)
    _kept(fresh, _days(27))
    window = weekly.window(fresh, RUN_DAY)
    assert key_day not in set(window["target_day"])
    assert drift.window_days(window) == 27


def test_the_report_gets_the_window_and_the_same_season_reference() -> None:
    private, public = _stores()
    build = FakeBuild()
    _run(private, public, build)
    [(reference, current)] = build.calls
    pd.testing.assert_frame_equal(reference, drift.season_reference(_reference(), RUN_DAY))
    pd.testing.assert_frame_equal(current, weekly.window(private, RUN_DAY))


@pytest.mark.parametrize("days", [0, 1, drift.MIN_DAYS - 1])
def test_a_short_window_is_saved_and_published_as_short(days: int) -> None:
    private, public = _stores(days)
    build = FakeBuild()
    out = _run(private, public, build)
    assert build.calls == []
    summary = _json(private, weekly.summary_key(RUN_DAY))
    assert (summary["status"], summary["window"]["days"]) == ("short", days)
    assert (summary["columns"], summary["flag"]) == ([], False)
    assert weekly.html_key(RUN_DAY) not in private.objects
    assert _json(public, weekly.PUBLIC_KEY)["status"] == "short"
    assert not out.flag


def test_a_window_of_exactly_the_minimum_is_scored() -> None:
    private, public = _stores(drift.MIN_DAYS)
    _run(private, public, FakeBuild())
    assert _json(private, weekly.summary_key(RUN_DAY))["status"] == "scored"


def test_a_scored_week_saves_its_report_and_summary() -> None:
    private, public = _stores()
    out = _run(private, public, FakeBuild(_drifting("temp_mean")))
    assert private.objects[weekly.html_key(RUN_DAY)] == b"<html>r</html>"
    summary = _json(private, weekly.summary_key(RUN_DAY))
    assert summary["run_day"] == RUN_DAY.isoformat()
    assert summary["window"] == {
        "first": (RUN_DAY - timedelta(days=27)).isoformat(),
        "last": RUN_DAY.isoformat(),
        "days": 28,
        "rows": 28 * len(SITES),
        "min_days": drift.MIN_DAYS,
    }
    assert [c["column"] for c in summary["columns"]] == list(drift.DRIFT_COLUMNS)
    temp = next(c for c in summary["columns"] if c["column"] == "temp_mean")
    assert temp == {"column": "temp_mean", "distance": 0.9, "threshold": 0.5, "drifted": True}
    assert (summary["drifted"], summary["flag"]) == (["temp_mean"], True)
    assert summary["decision"] == "D-086"
    assert summary["version"] == weekly.VERSION
    assert summary["written_at_utc"] == AT.isoformat()
    assert out.flag


def test_one_drifted_column_writes_a_flag_file_without_values() -> None:
    private, public = _stores()
    _run(private, public, FakeBuild(_drifting("wind_speed_mean")))
    flag = _json(private, weekly.flag_key(RUN_DAY))
    assert flag == {
        "kind": "drift",
        "run_day": RUN_DAY.isoformat(),
        "columns": ["wind_speed_mean"],
        "count": 1,
        "rule": "D-086",
        "written_at_utc": AT.isoformat(),
    }
    assert weekly.flag_key(RUN_DAY).startswith("reports/flags/drift/")


def test_no_drifted_column_writes_no_flag() -> None:
    private, public = _stores()
    out = _run(private, public, FakeBuild())
    assert weekly.flag_key(RUN_DAY) not in private.objects
    assert not out.flag


def test_a_distance_exactly_at_its_threshold_drifts() -> None:
    private, public = _stores()
    distances = dict.fromkeys(drift.DRIFT_COLUMNS, 0.1) | {"monitor": 0.5}
    _run(private, public, FakeBuild(distances))
    assert _json(private, weekly.summary_key(RUN_DAY))["drifted"] == ["monitor"]


def test_a_report_that_disagrees_with_the_rule_is_refused_and_writes_nothing() -> None:
    private, public = _stores()
    before = dict(private.objects)
    with pytest.raises(DriftRuleError, match="report calls 3 columns drifted, the rule 1"):
        _run(private, public, FakeBuild(_drifting("temp_mean"), count=3))
    assert private.objects == before
    assert public.objects == {}


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_a_distance_that_isnt_a_number_is_refused_by_column(bad: float) -> None:
    """The fake gives the report's own count, so it never calls the rule and `judge`'s own check
    refuses the distance (#350: with the rule's count, the fake had refused it first)."""
    private, public = _stores()
    before = dict(private.objects)
    with pytest.raises(DriftRuleError, match=r"^the distance for rh_mean is not a finite number$"):
        _run(private, public, FakeBuild(_drifting() | {"rh_mean": bad}, count=0))
    assert (private.objects, public.objects) == (before, {})


def test_a_dry_run_writes_nothing() -> None:
    private, public = _stores()
    before = dict(private.objects)
    out = _run(private, public, FakeBuild(_drifting("temp_mean")), write=False)
    assert (private.objects, public.objects) == (before, {})
    assert (out.written, out.published) == ((), False)
    assert out.flag
    assert out.summary["status"] == "scored"


class FailOn(MemoryStore):
    """A store that refuses writes to one key."""

    def __init__(self, base: MemoryStore, key: str) -> None:
        super().__init__()
        self.objects = dict(base.objects)
        self.key = key

    def create_if_absent(self, key: str, data: bytes) -> bool:
        if key == self.key:
            raise OSError("write refused")
        return super().create_if_absent(key, data)

    def put(self, key: str, data: bytes) -> None:
        if key == self.key:
            raise OSError("write refused")
        super().put(key, data)


@pytest.mark.parametrize("step", ["html", "summary", "flag"])
def test_a_failed_private_write_publishes_nothing(step: str) -> None:
    base, public = _stores()
    key = {
        "html": weekly.html_key(RUN_DAY),
        "summary": weekly.summary_key(RUN_DAY),
        "flag": weekly.flag_key(RUN_DAY),
    }[step]
    private = FailOn(base, key)
    with pytest.raises(OSError, match="write refused"):
        _run(private, public, FakeBuild(_drifting("temp_mean")))
    assert public.objects == {}


def test_the_summary_is_written_after_its_report() -> None:
    base, public = _stores()
    private = FailOn(base, weekly.html_key(RUN_DAY))
    with pytest.raises(OSError, match="write refused"):
        _run(private, public, FakeBuild())
    assert weekly.summary_key(RUN_DAY) not in private.objects


def test_a_failed_publish_keeps_the_record_and_a_rerun_finishes_it() -> None:
    private, _ = _stores()
    public = FailOn(MemoryStore(), weekly.PUBLIC_KEY)
    with pytest.raises(OSError, match="write refused"):
        _run(private, public, FakeBuild(_drifting("temp_mean")))
    assert weekly.summary_key(RUN_DAY) in private.objects
    assert weekly.flag_key(RUN_DAY) in private.objects
    fresh = MemoryStore()
    build = FakeBuild()
    out = _run(private, fresh, build)
    assert build.calls == [], "the stored summary is reused, not rebuilt"
    assert out.published
    assert _json(fresh, weekly.PUBLIC_KEY)["flag"] is True


def test_a_rerun_writes_nothing_new() -> None:
    private, public = _stores()
    _run(private, public, FakeBuild(_drifting("temp_mean")))
    before = (dict(private.objects), dict(public.objects))
    out = _run(private, public, FakeBuild())
    assert (private.objects, public.objects) == before
    assert (out.written, out.published) == ((), False)


def test_the_outcome_lists_what_it_wrote() -> None:
    private, public = _stores()
    out = _run(private, public, FakeBuild(_drifting("temp_mean")))
    assert out.written == (
        weekly.html_key(RUN_DAY),
        weekly.summary_key(RUN_DAY),
        weekly.flag_key(RUN_DAY),
    )
    assert out.published


def test_the_public_verdict_fits_its_schema_and_says_preliminary() -> None:
    private, public = _stores()
    _run(private, public, FakeBuild(_drifting("temp_mean")))
    payload = _json(public, weekly.PUBLIC_KEY)
    check_public(payload, "drift_latest")
    assert payload["preliminary"] is True
    assert payload["notice"] == weekly.NOTICE
    assert "preliminary, not validated" in weekly.NOTICE
    assert payload["run_day"] == RUN_DAY.isoformat()
    assert payload["flag"] is True
    assert "written_at_utc" not in payload
    assert "rows" not in payload["window"]


def test_the_public_verdict_rounds_distances_to_4_places() -> None:
    private, public = _stores()
    _run(private, public, FakeBuild(_drifting() | {"temp_mean": 0.123456789}))
    columns = _json(public, weekly.PUBLIC_KEY)["columns"]
    temp = next(c for c in columns if c["column"] == "temp_mean")
    assert (temp["distance"], temp["threshold"]) == (0.1235, 0.5)


def test_the_public_schema_refuses_an_extra_field() -> None:
    summary = weekly.judge(
        _reference(), pd.DataFrame(), run_day=RUN_DAY, thresholds=THRESHOLDS, build=FakeBuild()
    )[0]
    payload: dict[str, Any] = weekly.public_payload(summary) | {"site_rows": []}
    with pytest.raises(PublishRefusedError, match="drift_latest schema"):
        check_public(payload, "drift_latest")


def test_the_public_verdict_never_goes_back_a_week() -> None:
    private, public = _stores(40)
    _run(private, public, FakeBuild())
    newer = public.objects[weekly.PUBLIC_KEY]
    out = _run(private, public, FakeBuild(), run_day=RUN_DAY - timedelta(days=7))
    assert public.objects[weekly.PUBLIC_KEY] == newer
    assert not out.published


def test_a_later_week_replaces_the_public_verdict() -> None:
    private = MemoryStore()
    _kept(private, _days(40, RUN_DAY + timedelta(days=7)))
    public = MemoryStore()
    _run(private, public, FakeBuild())
    out = _run(private, public, FakeBuild(), run_day=RUN_DAY + timedelta(days=7))
    assert out.published
    later = (RUN_DAY + timedelta(days=7)).isoformat()
    assert _json(public, weekly.PUBLIC_KEY)["run_day"] == later


def test_a_changed_verdict_for_the_same_week_replaces_the_public_one() -> None:
    private, public = _stores()
    _run(private, public, FakeBuild())
    current = public.objects[weekly.PUBLIC_KEY]
    public.objects[weekly.PUBLIC_KEY] = current.replace(b'"flag": false', b'"flag": true')
    out = _run(private, public, FakeBuild())
    assert out.published
    assert public.objects[weekly.PUBLIC_KEY] == current


class RaceStore(MemoryStore):
    """Another run writes the summary between this run's read and its write."""

    def __init__(self, base: MemoryStore, winner: bytes | None) -> None:
        super().__init__()
        self.objects = dict(base.objects)
        self.winner = winner

    def create_if_absent(self, key: str, data: bytes) -> bool:
        if key == weekly.summary_key(RUN_DAY):
            if self.winner is not None:
                self.objects[key] = self.winner
            return False
        return super().create_if_absent(key, data)


def test_a_summary_written_by_another_run_meanwhile_is_the_one_used() -> None:
    base, public = _stores()
    winner = MemoryStore()
    winner.objects = dict(base.objects)
    _run(winner, MemoryStore(), FakeBuild(_drifting("temp_mean")))
    stored = winner.objects[weekly.summary_key(RUN_DAY)]
    private = RaceStore(base, stored)
    out = _run(private, public, FakeBuild())
    assert out.summary == json.loads(stored)
    assert out.written == (weekly.html_key(RUN_DAY), weekly.flag_key(RUN_DAY))
    assert _json(public, weekly.PUBLIC_KEY)["flag"] is True


def test_a_summary_that_exists_but_cant_be_read_is_refused_by_key() -> None:
    base, public = _stores()
    private = RaceStore(base, None)
    key = weekly.summary_key(RUN_DAY)
    with pytest.raises(DriftRuleError, match=rf"^{key} exists but can't be read$"):
        _run(private, public, FakeBuild())
    assert public.objects == {}
