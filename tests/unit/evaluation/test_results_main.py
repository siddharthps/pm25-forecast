"""The results file's command line (#335): `python -m airwatch.evaluation.results`.

- A refused build (a missing, malformed or stale report) exits 1, writes nothing and logs why.
- A good build is written and exits 0, logging the files.
- Any other error is not swallowed: it propagates, so the run fails loudly.

`build` and `write` are swapped for recorders; no report is read and no file written.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import results

BUILT = object()
PATHS = [Path("results/results.json"), Path("results/chart_models.json")]


class StaleReportError(ReportableError):
    """Stands in for one of the build's own refusals."""


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> Callable[[Any], list[Any]]:
    monkeypatch.setattr(results, "configure", lambda: None)

    def install(built: Any) -> list[Any]:
        written: list[Any] = []

        def build() -> Any:
            if isinstance(built, Exception):
                raise built
            return built

        def write(made: Any) -> list[Path]:
            written.append(made)
            return PATHS

        monkeypatch.setattr(results, "build", build)
        monkeypatch.setattr(results, "write", write)
        return written

    return install


def test_a_refused_build_exits_1_and_writes_nothing(
    run: Callable[[Any], list[Any]], caplog: pytest.LogCaptureFixture
) -> None:
    written = run(StaleReportError("stale_report: cv/xgboost.json"))
    with caplog.at_level(logging.INFO, logger=results.log.name):
        assert results.main() == 1
    assert written == []
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.ERROR, "results not written: stale_report: cv/xgboost.json")
    ]


def test_a_good_build_is_written_and_exits_0(
    run: Callable[[Any], list[Any]], caplog: pytest.LogCaptureFixture
) -> None:
    written = run(BUILT)
    with caplog.at_level(logging.INFO, logger=results.log.name):
        assert results.main() == 0
    assert written == [BUILT]
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "wrote results/results.json, results/chart_models.json")
    ]


def test_an_error_of_another_kind_propagates(run: Callable[[Any], list[Any]]) -> None:
    written = run(KeyError("headline"))
    with pytest.raises(KeyError, match="headline"):
        results.main()
    assert written == []
