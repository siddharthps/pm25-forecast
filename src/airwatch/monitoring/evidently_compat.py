"""Evidently on pandas 3.1, with its telemetry off (#232, T24; D-086).

Evidently 0.7.23, the newest release, imports `infer_dtype_from_object` from
`pandas.core.dtypes.common`, which pandas 3.1 removed, so `import evidently` fails on our lock.
Only Evidently's legacy column-type test calls it, and the drift report never runs that test.
`install_stub` puts the name back as a function that raises, so it can stop a run but never
change a result; it never replaces a real function. A test fails once an Evidently release
imports without it, which is when the stub goes (D-086).

Evidently also bundles a telemetry client that can send usage events, with the CI's repository
and user names, to its makers. It reads `DO_NOT_TRACK` and `ITERATIVE_DO_NOT_TRACK` each time
it would send, so both are set in the process environment before Evidently loads.

Import Evidently only through `load_evidently`.
"""

import importlib
import os
from types import ModuleType

import pandas.core.dtypes.common as pandas_common

__all__ = [
    "REMOVED",
    "TELEMETRY_OFF",
    "install_stub",
    "load_evidently",
    "removed_in_pandas_3_1",
]

REMOVED = "infer_dtype_from_object"
TELEMETRY_OFF = {"DO_NOT_TRACK": "1", "ITERATIVE_DO_NOT_TRACK": "1"}


def removed_in_pandas_3_1(*_args: object, **_kwargs: object) -> None:
    """The stub: Evidently imports this name; calling it means a code path we don't use ran."""
    raise NotImplementedError(f"{REMOVED} was removed in pandas 3.1 (D-086)")


def install_stub() -> bool:
    """Put the removed name back if it is missing; True when the stub was installed."""
    if hasattr(pandas_common, REMOVED):
        return False
    setattr(pandas_common, REMOVED, removed_in_pandas_3_1)
    return True


def load_evidently(module: str = "evidently") -> ModuleType:
    """An Evidently module, with telemetry switched off for the process and the stub in place."""
    os.environ.update(TELEMETRY_OFF)
    install_stub()
    return importlib.import_module(module)
