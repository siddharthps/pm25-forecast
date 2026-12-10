"""T27's key (#79 box 5, #81 box 3; D-008, D-091), on made-up data only.

Without the key, the bootstrap refuses any 2025 row and `results.write` refuses any filled
test-period key, writing nothing; with it, both let the values through. A scan of every module
under `src/` and `scripts/` finds no creator of the key but `airwatch.evaluation.final_test`, and
the scan itself is shown to catch a planted creator in each form it looks for.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import results
from airwatch.evaluation.bootstrap import mae_gap_interval
from airwatch.evaluation.guard import (
    CREATOR,
    TEST_KEYS,
    TestPeriodError,
    TestRead,
    filled_test_keys,
)
from airwatch.observations.metadata import TEST_YEAR
from tests.unit.evaluation.test_results import make_reports

ALLOWED = Path("src") / Path(*CREATOR.split(".")).with_suffix(".py")
SCANNED = (Path("src"), Path("scripts"))


def _errors(n: int) -> tuple[np.ndarray, np.ndarray]:
    return np.full(n, 2.0), np.full(n, 1.0)


def _span(first: date, n: int) -> list[date]:
    return [first + timedelta(days=k) for k in range(n)]


def test_the_test_year_is_d008s() -> None:
    assert TEST_YEAR == 2025
    assert CREATOR == "airwatch.evaluation.final_test"


def test_the_bootstrap_refuses_test_year_rows_without_the_key() -> None:
    dates = _span(date(2024, 12, 29), 6)
    with pytest.raises(
        TestPeriodError, match=r"^bootstrap: 3 in the test period, without T27's key \(D-008\)$"
    ):
        mae_gap_interval(dates, *_errors(6), resamples=20)


@pytest.mark.parametrize("wrong", [object(), "TestRead", True])
def test_the_bootstrap_refuses_anything_but_the_key(wrong: Any) -> None:
    dates = _span(date(2025, 3, 1), 10)
    with pytest.raises(TestPeriodError, match=r"^bootstrap: 10 in the test period,"):
        mae_gap_interval(dates, *_errors(10), resamples=20, key=wrong)


def test_a_subclass_of_the_key_is_refused() -> None:
    class Forged(TestRead):
        pass

    with pytest.raises(TestPeriodError, match=r"^bootstrap: 1 in the test period,"):
        mae_gap_interval([date(2025, 6, 1)], *_errors(1), resamples=20, key=Forged())


def test_the_bootstrap_runs_on_the_test_year_with_the_key() -> None:
    dates = _span(date(2025, 12, 20), 12)
    got = mae_gap_interval(dates, *_errors(12), resamples=20, key=TestRead())
    assert (got.gap, got.low, got.high, got.verdict) == (1.0, 1.0, 1.0, "better")


@pytest.mark.parametrize("first", [date(2024, 12, 1), date(2026, 1, 1)])
def test_the_bootstrap_needs_no_key_outside_the_test_year(first: date) -> None:
    dates = _span(first, 31)
    assert mae_gap_interval(dates, *_errors(31), resamples=20).gap == 1.0


def test_the_test_keys_are_the_headlines_scores_and_test_vs() -> None:
    assert TEST_KEYS == (
        ("headline", "test_mae"),
        ("headline", "skill_vs_persistence"),
        ("test_vs",),
    )


def _leaf_paths(node: Any, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    if isinstance(node, dict):
        return [p for k, v in node.items() for p in _leaf_paths(v, (*path, k))]
    return [path]


def _test_leaves(built: results.Built) -> list[tuple[str, ...]]:
    return [p for p in _leaf_paths(built.results) if any(p[: len(key)] == key for key in TEST_KEYS)]


def _set(data: dict[str, Any], path: tuple[str, ...], value: object) -> None:
    for part in path[:-1]:
        data = data[part]
    data[path[-1]] = value


def test_every_test_key_is_counted_and_nothing_else(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    leaves = _test_leaves(built)
    assert len(leaves) == 2 + 3 * 5
    assert filled_test_keys(built.results) == 0
    for k, path in enumerate(leaves, start=1):
        _set(built.results, path, 1.5)
        assert filled_test_keys(built.results) == k
    built.results["live"]["as_of"] = "2026-12-30"
    built.results["headline"]["model"] = "tcn"
    assert filled_test_keys(built.results) == len(leaves)


def test_write_refuses_each_filled_test_key_without_the_key_and_writes_nothing(
    tmp_path: Path,
) -> None:
    template = results.build(make_reports(tmp_path / "reports"))
    for path in _test_leaves(template):
        built = dataclasses.replace(template, results=copy.deepcopy(template.results))
        _set(built.results, path, 0.0)
        out = tmp_path / "out"
        with pytest.raises(
            TestPeriodError,
            match=r"^results\.json: 1 in the test period, without T27's key \(D-008\)$",
        ):
            results.write(built, out)
        assert not out.exists()


def test_a_headline_off_the_schema_is_left_to_the_schema(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    built.results["headline"] = "tcn"
    assert filled_test_keys(built.results) == 0
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at headline$"):
        results.write(built, tmp_path / "out")


def test_write_with_the_key_passes_the_guard_and_meets_the_schema(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    built.results["test_vs"]["cams"]["mae"] = 1.5
    with pytest.raises(ReportableError, match=r"schema: refused at test_vs/cams/mae$"):
        results.write(built, tmp_path / "out", key=TestRead())


def test_write_needs_no_key_while_the_test_keys_are_null(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    assert [p.name for p in results.write(built, tmp_path / "out")] == [
        "results.json",
        "chart_models.json",
    ]


def _names(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            found.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            found.add(sub.attr)
    return found


def creators(root: Path) -> list[Path]:
    """Every `.py` file under `root` that calls `TestRead` or imports it under another name."""
    found = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            called = isinstance(node, ast.Call) and "TestRead" in _names(node.func)
            renamed = isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                alias.name.split(".")[-1] == "TestRead" and alias.asname for alias in node.names
            )
            if called or renamed:
                found.append(path)
                break
    return found


def test_only_the_final_test_creates_the_key() -> None:
    found = [path for root in SCANNED for path in creators(root)]
    assert set(found) <= {ALLOWED}


@pytest.mark.parametrize(
    "planted",
    [
        "from airwatch.evaluation.guard import TestRead\nkey = TestRead()\n",
        "from airwatch.evaluation import guard\nkey = guard.TestRead()\n",
        "from airwatch.evaluation.guard import TestRead\nkey = TestRead.__new__(TestRead)\n",
        "from airwatch.evaluation.guard import TestRead as K\n",
        "import copy\nfrom airwatch.evaluation import guard\nk = copy.copy(guard.TestRead())\n",
    ],
)
def test_the_scan_finds_a_planted_creator(tmp_path: Path, planted: str) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "clean.py").write_text("x: 'TestRead | None' = None\n", encoding="utf-8")
    (tmp_path / "pkg" / "leak.py").write_text(planted, encoding="utf-8")
    assert creators(tmp_path) == [tmp_path / "pkg" / "leak.py"]


def test_the_scan_reads_the_modules_that_take_the_key() -> None:
    scanned = {path for root in SCANNED for path in root.rglob("*.py")}
    evaluation = Path("src/airwatch/evaluation")
    assert {evaluation / "bootstrap.py", evaluation / "results.py"} <= scanned
