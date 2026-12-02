"""Fail a test run slower than its calibrated limit (#83, D-046, #163, D-070).

The limit is `SUITE_BUDGET_UNITS` times the probe's time on the same machine: a fixed piece of
pandas work, timed just before the run (the fastest of a few repeats). CI's runners come on
CPUs up to 1.8 times apart, and the suite's time follows the probe's, so the limit in seconds
grows on a slow runner and shrinks on a fast one. Unset, nothing is timed and the probe doesn't
run. A value that isn't a positive finite number is a usage error, so a typo can't switch the
check off. Timing starts before collection, so a slow import counts too. Under xdist only the
controller probes and judges; workers don't.
"""

import math
import os
import platform
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ENV = "SUITE_BUDGET_UNITS"
REPEATS = 7
ROWS = 1_500_000
SITES = 200
WINDOW = 24
WORK_CHECKSUM = (SITES, 149_262_998)
_BUDGET = pytest.StashKey[float | None]()
_PROBE = pytest.StashKey[float]()
_START = pytest.StashKey[float]()
_ELAPSED = pytest.StashKey[float]()


def work() -> tuple[int, int]:
    rng = np.random.default_rng(163)
    frame = pd.DataFrame({"site": rng.integers(0, SITES, ROWS), "value": rng.normal(10, 3, ROWS)})
    grouped = frame.groupby("site")["value"].agg(["mean", "std", "max"])
    frame["value"].rolling(WINDOW, min_periods=1).mean()
    return len(grouped), int(frame["site"].sum())


def probe_seconds(clock: Callable[[], float] = time.perf_counter) -> float:
    times = []
    for _ in range(REPEATS):
        start = clock()
        work()
        times.append(clock() - start)
    return min(times)


def _cpu() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or "unknown CPU"


def _parse(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        budget = float(raw)
    except ValueError:
        budget = math.nan
    if not (math.isfinite(budget) and budget > 0):
        raise pytest.UsageError(f"{ENV} must be a positive number of probe units, got {raw!r}")
    return budget


def pytest_configure(config: pytest.Config) -> None:
    budget = _parse(os.environ.get(ENV))
    config.stash[_BUDGET] = budget
    if budget is not None and not hasattr(config, "workerinput"):
        config.stash[_PROBE] = probe_seconds()


def pytest_sessionstart(session: pytest.Session) -> None:
    session.config.stash[_START] = time.monotonic()


def pytest_sessionfinish(session: pytest.Session) -> None:
    config = session.config
    if config.stash[_BUDGET] is None or hasattr(config, "workerinput"):
        return
    elapsed = time.monotonic() - config.stash[_START]
    config.stash[_ELAPSED] = elapsed
    if elapsed > _limit(config) and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _limit(config: pytest.Config) -> float:
    budget = config.stash[_BUDGET]
    assert budget is not None
    return budget * config.stash[_PROBE]


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    elapsed = config.stash.get(_ELAPSED, None)
    if elapsed is None:
        return
    limit = _limit(config)
    how = f"{config.stash[_BUDGET]:g} units x probe {config.stash[_PROBE]:.4f} s; {ENV}, D-070"
    if elapsed > limit:
        terminalreporter.write_line(
            f"FAILED: the run took {elapsed:.1f} s, over its limit of {limit:g} s ({how})",
            red=True,
        )
    else:
        terminalreporter.write_line(
            f"suite time {elapsed:.1f} s, limit {limit:.3g} s ({how}) on {_cpu()}"
        )
