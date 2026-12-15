"""Stop a test run that lacks PEP 597's flag (#322, D-108).

With `PYTHONWARNDEFAULTENCODING=1`, every text open without an encoding raises
`EncodingWarning`, which the suite's `error` filter makes a failure. Python reads the variable
only at start, so pytest can't turn it on: a run without it is a usage error before any test,
so a CI job or a local command that drops it can't pass quietly. Under xdist the controller and
every worker check, each in its own interpreter.
"""

import sys

import pytest

ENV = "PYTHONWARNDEFAULTENCODING"


def pytest_configure() -> None:
    if not sys.flags.warn_default_encoding:
        raise pytest.UsageError(
            f"{ENV}=1 is not set: Python reads it only at start, so put it before the command "
            "(DEVELOPMENT.md, #322, D-108)"
        )
