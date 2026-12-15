"""Evidently on pandas 3.1, with its telemetry off (#232, T24; D-086).

pandas 3.1 removed `pandas.core.dtypes.common.infer_dtype_from_object`, which Evidently 0.7.23
imports for its legacy column-type test, never used here. The stub puts the name back and
raises if it is ever called, so it can stop a run but never change a result. Evidently's
telemetry reads two switches at send time; both are set for the whole process before it loads.
"""

import os
import subprocess
import sys

import pandas.core.dtypes.common as pandas_common
import pytest

from airwatch.monitoring import evidently_compat as compat

pytestmark = pytest.mark.evidently


def test_loading_turns_both_telemetry_switches_off() -> None:
    compat.load_evidently()
    assert os.environ["DO_NOT_TRACK"] == "1"
    assert os.environ["ITERATIVE_DO_NOT_TRACK"] == "1"
    telemetry = compat.load_evidently("evidently.telemetry")
    assert not telemetry.event_logger.is_enabled()


def test_the_stub_raises_when_called() -> None:
    compat.load_evidently()
    with pytest.raises(NotImplementedError, match=r"removed in pandas 3\.1"):
        getattr(pandas_common, compat.REMOVED)("int64")


def test_a_real_function_is_never_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    def real(_dtype: object) -> type:
        return int

    monkeypatch.setattr(pandas_common, compat.REMOVED, real)
    assert not compat.install_stub()
    assert getattr(pandas_common, compat.REMOVED) is real


def test_the_stub_is_installed_only_where_the_name_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(pandas_common, compat.REMOVED, raising=False)
    assert compat.install_stub()
    assert getattr(pandas_common, compat.REMOVED) is compat.removed_in_pandas_3_1


def test_the_stub_is_still_needed() -> None:
    """Fails once an Evidently release imports on our pandas without it: remove the stub then."""
    env = {**os.environ, "DO_NOT_TRACK": "1", "ITERATIVE_DO_NOT_TRACK": "1"}
    plain = subprocess.run(
        [sys.executable, "-c", "import evidently"],
        capture_output=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert plain.returncode != 0, "Evidently now imports without the stub: remove it (D-086)"
    assert f"cannot import name '{compat.REMOVED}'" in plain.stderr
