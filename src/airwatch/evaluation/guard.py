"""T27's key: only the single test read may put 2025 into a result (#79, #81; D-008, D-091).

`TestRead` is the key. Only `airwatch.evaluation.final_test` creates one, after T27's freeze flag
and one-time marker; a scan test reads every module under `src/` and `scripts/` and fails on any
other creator. The places a 2025 number could leave the pipeline refuse it without the key: the
bootstrap refuses any row dated in the test year, and `results.write` refuses any test-period key
that isn't null. It stops mistakes, not intent: Python can't hide a class from a caller set on
using it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from airwatch.errors import ReportableError

__all__ = [
    "CREATOR",
    "TEST_KEYS",
    "TestPeriodError",
    "TestRead",
    "filled_test_keys",
    "require_key",
]

CREATOR = "airwatch.evaluation.final_test"
TEST_KEYS: tuple[tuple[str, ...], ...] = (
    ("headline", "test_mae"),
    ("headline", "skill_vs_persistence"),
    ("test_vs",),
)


class TestPeriodError(ReportableError):
    """A test-period value reached a guarded place without T27's key (D-008)."""

    __test__ = False


class TestRead:
    """T27's key: proof that the caller is the single test read."""

    __test__ = False
    __slots__ = ()


def require_key(where: str, count: int, key: object) -> None:
    """Refuse `count` test-period values at `where` unless `key` is T27's own."""
    if count and type(key) is not TestRead:
        raise TestPeriodError(f"{where}: {count} in the test period, without T27's key (D-008)")


def _filled(node: object) -> int:
    if isinstance(node, Mapping):
        return sum(_filled(value) for value in node.values())
    return int(node is not None)


def filled_test_keys(results: Mapping[str, Any]) -> int:
    """How many of `results.json`'s test-period leaves hold a value."""
    count = 0
    for path in TEST_KEYS:
        node: object = results
        for part in path:
            node = node.get(part) if isinstance(node, Mapping) else None
        count += _filled(node)
    return count
