"""The live snapshot's "must never" rules (#366; D-091, D-114), on generated data.

- The live write never changes anything outside `live` and its checksum: any leaf changed
  elsewhere is refused and the file on disk is kept, and test values already on disk are copied
  through unchanged.
- Nothing recorded or scored after the as-of date changes the snapshot: the loader never reads it.
"""

from __future__ import annotations

import copy
import json
import tempfile
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from airwatch.errors import ReportableError
from airwatch.evaluation import live_snapshot, results
from tests.unit.evaluation.test_live_snapshot import AS_OF, LAUNCH, MODEL, private_store, window
from tests.unit.evaluation.test_results import make_reports
from tests.unit.evaluation.test_results_live import SHOWN
from tests.unit.forecast.test_track import A, day

PM = st.floats(0.0, 200.0, allow_nan=False)


@cache
def _disk() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        return json.dumps(results.build(make_reports(Path(tmp) / "reports")).results)


def _leaves(node: object, path: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    if isinstance(node, dict) and node:
        return [leaf for k, v in node.items() for leaf in _leaves(v, (*path, k))]
    if isinstance(node, list) and node:
        return [leaf for k, v in enumerate(node) for leaf in _leaves(v, (*path, k))]
    return [path]


def _outside_live() -> list[tuple[Any, ...]]:
    return [p for p in _leaves(json.loads(_disk())) if p[0] != "live"]


def _set(data: Any, path: tuple[Any, ...], value: object) -> None:
    for part in path[:-1]:
        data = data[part]
    data[path[-1]] = value


def _with_live(disk: dict[str, Any]) -> dict[str, Any]:
    new = copy.deepcopy(disk)
    new["live"] = copy.deepcopy(SHOWN)
    new["sources"] = dict(sorted({**disk["sources"], results.LIVE_REPORT: "a" * 64}.items()))
    return new


BASELINES = ("persistence", "climatology", "cams")
COMPARISON = st.fixed_dictionaries(
    {
        "mae": PM,
        "gap": PM,
        "ci_low": PM,
        "ci_high": PM,
        "verdict": st.sampled_from(["better", "no clear difference", "worse"]),
    }
)


@given(
    st.none() | st.tuples(PM, PM),
    st.dictionaries(st.sampled_from(BASELINES), COMPARISON),
)
def test_test_values_already_on_disk_are_copied_through(
    headline: tuple[float, float] | None, test_vs: dict[str, Any]
) -> None:
    disk = json.loads(_disk())
    if headline is not None:
        disk["headline"]["test_mae"], disk["headline"]["skill_vs_persistence"] = headline
    disk["test_vs"].update(test_vs)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        (out / "results.json").write_bytes(results._text(disk))
        written = json.loads(results.write_live(_with_live(disk), out).read_bytes())
    assert {k: v for k, v in written.items() if k not in ("live", "sources")} == {
        k: v for k, v in disk.items() if k not in ("live", "sources")
    }
    assert {k: v for k, v in written["sources"].items() if k != results.LIVE_REPORT} == disk[
        "sources"
    ]


@given(st.data(), st.one_of(PM, st.text(max_size=5), st.none()))
def test_any_change_outside_live_is_refused_and_the_file_kept(
    data: st.DataObject, value: object
) -> None:
    disk = json.loads(_disk())
    path = data.draw(st.sampled_from(_outside_live()))
    new = _with_live(disk)
    current: Any = new
    for part in path:
        current = current[part]
    if current == value:
        return
    _set(new, path, value)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        before = results._text(disk)
        (out / "results.json").write_bytes(before)
        with pytest.raises(ReportableError, match=r"the live write would change"):
            results.write_live(new, out)
        assert (out / "results.json").read_bytes() == before


@given(st.lists(st.tuples(PM, PM, PM), min_size=1, max_size=4))
def test_days_after_the_snapshot_never_change_it(later: list[tuple[float, float, float]]) -> None:
    days = window()
    base = live_snapshot.load(private_store(days), AS_OF)
    for k, (issued, actual, cams_mean) in enumerate(later):
        days.add(
            day(LAUNCH + MODEL + k),
            issued={A: issued},
            actual={A: actual},
            kept={A: issued},
            cams_means={A: cams_mean},
        )
    loaded = live_snapshot.load(private_store(days), AS_OF)
    assert loaded == base
    assert date.fromisoformat(max(s["forecast_date"] for s in loaded[0])) == AS_OF
