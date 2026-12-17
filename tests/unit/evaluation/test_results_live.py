"""`results.json`'s live keys (#366; D-044, D-080, D-091, D-114).

- `build` fills `live` from the snapshot's report when it exists, rounded for the page, its
  sha256 in `sources`; without it, every live leaf is null.
- After the test read, `write_live` changes only `live` and that checksum in the file on disk: it
  refuses any other change, so it can copy a test value through but never create one.
- The schema takes `live` all null or all filled, never half.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import results
from tests.unit.evaluation.test_results import make_reports

REPORT: dict[str, Any] = {
    "as_of": "2026-12-23",
    "headline": "tcn",
    "model": {"first_day": "2026-12-10", "days_scored": 14, "mae": 2.34567},
    "model_vs": {
        "persistence": {
            "mae": 3.0049,
            "gap": 0.65923,
            "ci_low": -0.004,
            "ci_high": 1.2,
            "verdict": "no clear difference",
        },
        "climatology": {
            "mae": 2.1,
            "gap": -0.24567,
            "ci_low": -0.9,
            "ci_high": -0.01,
            "verdict": "worse",
        },
        "cams": {"mae": 4.0, "gap": 1.65433, "ci_low": 0.5, "ci_high": 2.5, "verdict": "better"},
    },
    "launch_period": {"first_day": "2026-11-20", "days_scored": 20, "mae": 3.456},
    "common_monitor_days": 139,
    "left_out": [],
    "empty_days": [],
}
SHOWN = {
    "as_of": "2026-12-23",
    "model": {"first_day": "2026-12-10", "days_scored": 14, "mae": 2.35},
    "model_vs": {
        "persistence": {
            "mae": 3.0,
            "gap": 0.66,
            "ci_low": 0.0,
            "ci_high": 1.2,
            "verdict": "no clear difference",
        },
        "climatology": {
            "mae": 2.1,
            "gap": -0.25,
            "ci_low": -0.9,
            "ci_high": -0.01,
            "verdict": "worse",
        },
        "cams": {"mae": 4.0, "gap": 1.65, "ci_low": 0.5, "ci_high": 2.5, "verdict": "better"},
    },
    "launch_period": {"first_day": "2026-11-20", "days_scored": 20, "mae": 3.46},
}


def with_report(root: Path, report: dict[str, Any] = REPORT) -> Path:
    path = root / results.LIVE_REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(report).encode())
    return path


def test_live_section_rounds_for_the_page_and_keeps_the_verdicts() -> None:
    shown = results.live_section(REPORT)
    assert shown == SHOWN
    assert math.copysign(1.0, shown["model_vs"]["persistence"]["ci_low"]) == 1.0


def test_build_fills_live_from_the_snapshots_report(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    path = with_report(root)
    built = results.build(root)
    assert built.results["live"] == SHOWN
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert built.results["sources"][results.LIVE_REPORT] == sha
    results.check(built.results)


def test_with_live_changes_only_live_and_its_checksum(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    disk = results.build(root).results
    path = with_report(root)
    got = results.with_live(disk, root)
    assert got["live"] == SHOWN
    assert got["sources"] == dict(
        sorted({**disk["sources"], results.LIVE_REPORT: _sha(path)}.items())
    )
    assert {k: v for k, v in got.items() if k not in ("live", "sources")} == {
        k: v for k, v in disk.items() if k not in ("live", "sources")
    }
    assert disk["live"]["as_of"] is None


def test_with_live_refuses_a_missing_report(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    with pytest.raises(ReportableError, match=r"^report missing: live/snapshot\.json$"):
        results.with_live(results.build(root).results, root)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _on_disk(tmp_path: Path) -> tuple[Path, Path]:
    root = make_reports(tmp_path / "reports")
    out = tmp_path / "out"
    results.write(results.build(root), out)
    with_report(root)
    return root, out


def test_write_live_writes_the_new_live_keys(tmp_path: Path) -> None:
    root, out = _on_disk(tmp_path)
    disk = json.loads((out / "results.json").read_bytes())
    path = results.write_live(results.with_live(disk, root), out)
    assert path == out / "results.json"
    assert json.loads(path.read_bytes())["live"] == SHOWN
    assert path.read_bytes().endswith(b"}\n")


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda r: r["headline"].update(test_mae=1.5), "headline"),
        (lambda r: r["test_vs"]["cams"].update(gap=0.5), "test_vs"),
        (lambda r: r["cv"].clear(), "cv"),
        (lambda r: r["sources"].update({"cv/new.json": "0" * 64}), "sources"),
        (lambda r: r["sources"].pop("cv/ridge.json"), "sources"),
        (lambda r: r.pop("skew"), "skew"),
        (lambda r: r.pop("sources"), "sources"),
        (lambda r: r.update(extra=1), "extra"),
        (lambda r: r.update(extra=None), "extra"),
    ],
)
def test_write_live_refuses_any_change_outside_live_and_writes_nothing(
    tmp_path: Path, change: Any, where: str
) -> None:
    root, out = _on_disk(tmp_path)
    before = (out / "results.json").read_bytes()
    new = results.with_live(json.loads(before), root)
    change(new)
    with pytest.raises(
        ReportableError,
        match=rf"^results\.json: the live write would change {where} \(D-114\)$",
    ):
        results.write_live(new, out)
    assert (out / "results.json").read_bytes() == before


def test_write_live_copies_test_values_already_on_disk_through(tmp_path: Path) -> None:
    root, out = _on_disk(tmp_path)
    disk = json.loads((out / "results.json").read_bytes())
    disk["headline"]["test_mae"] = 2.5
    (out / "results.json").write_bytes(results._text(disk))
    new = results.with_live(disk, root)
    written = json.loads(results.write_live(new, out).read_bytes())
    assert written["headline"]["test_mae"] == 2.5
    assert written["live"] == SHOWN


def test_write_live_refuses_a_missing_results_file(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    with_report(root)
    new = results.with_live(results.build(root).results, root)
    with pytest.raises(ReportableError, match=r"^results\.json missing: run the results first$"):
        results.write_live(new, tmp_path / "nowhere")
    assert not (tmp_path / "nowhere").exists()


def test_write_live_refuses_live_off_the_schema_and_writes_nothing(tmp_path: Path) -> None:
    root, out = _on_disk(tmp_path)
    before = (out / "results.json").read_bytes()
    new = results.with_live(json.loads(before), root)
    new["live"]["model_vs"]["cams"]["verdict"] = "clearly better"
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at live$"):
        results.write_live(new, out)
    assert (out / "results.json").read_bytes() == before


def _live(results_dict: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(results_dict)
    out["live"] = live
    return out


@pytest.mark.parametrize(
    "damage",
    [
        lambda live: live.update(as_of=None),
        lambda live: live["model"].update(mae=None),
        lambda live: live["launch_period"].update(first_day=None),
        lambda live: live["model_vs"]["climatology"].update(verdict=None),
        lambda live: live["model"].update(days_scored=0),
        lambda live: live["model"].update(mae=-0.1),
        lambda live: live.update(as_of="23 December"),
        lambda live: live["model_vs"].pop("cams"),
    ],
)
def test_the_schema_refuses_a_half_filled_or_malformed_live(tmp_path: Path, damage: Any) -> None:
    base = results.build(make_reports(tmp_path / "reports")).results
    results.check(_live(base, SHOWN))
    live = copy.deepcopy(SHOWN)
    damage(live)
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at live$"):
        results.check(_live(base, live))


def test_the_schema_still_takes_the_pending_all_null_live(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    results.check(built.results)
    assert built.results["live"]["as_of"] is None
