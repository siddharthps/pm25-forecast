"""The warnings pytest ignores stay narrow and temporary (D-067, D-086).

SQLAlchemy 2.1's `noload` deprecation comes from MLflow 3.18.0's own table mappings. It may only
ever come from someone else's code, and the exception ends when an MLflow release includes the
fix (mlflow/mlflow#27467).

Six more come from Evidently's dependencies on pandas 3.1, numpy 2 and litestar 2.23 (#232):
each is ignored only for the third-party module raising it, so the same warning raised from our
own code is still an error, as every warning is in this suite.

Ten come from PEP 597's flag (#322, D-108; loky's cgroup read added by #338): other people's
text opens without an encoding, and their calls to `locale.getpreferredencoding()`, each ignored
for its module only, so our own `EncodingWarning` still fails (tests/unit/test_encoding_guard.py).
"""

import importlib.metadata
import tomllib
import warnings
from pathlib import Path

import pytest
from packaging.version import Version
from pandas.errors import Pandas4Warning

ROOT = Path(__file__).resolve().parents[2]
IGNORED = "ignore:The ``noload`` loader strategy is deprecated:sqlalchemy.exc.SADeprecationWarning"
EVIDENTLY_IGNORED = [
    "ignore:The 'mode.chained_assignment' option is deprecated:pandas.errors.Pandas4Warning:"
    "plotly\\.figure_factory\\._county_choropleth",
    "ignore:The inplace keyword in DataFrame.dropna is deprecated:pandas.errors.Pandas4Warning:"
    "evidently\\.legacy\\.calculations\\.data_drift",
    "ignore:numpy.core is deprecated:DeprecationWarning:evidently\\.legacy\\.tests\\.utils",
    "ignore:Call to deprecated function 'Dependency':DeprecationWarning:litestar\\.",
    "ignore:Use of deprecated class 'DependencyKwarg':DeprecationWarning:litestar\\.",
    "ignore:invalid escape sequence:SyntaxWarning:"
    ".*[\\\\/]evidently[\\\\/]descriptors[\\\\/]text_match",
]
OPEN = "ignore:'encoding' argument not specified:EncodingWarning:"
LOCALE = "ignore:UTF-8 Mode affects locale.getpreferredencoding:EncodingWarning:"
ENCODING_IGNORED = [
    OPEN + "axe_playwright_python\\.base",
    OPEN + "botocore\\.configloader",
    OPEN + "joblib\\.externals\\.loky\\.backend\\.context",
    OPEN + "matplotlib\\.font_manager",
    OPEN + "nltk\\.pathsec",
    OPEN + "prefect\\.logging\\.configuration",
    OPEN + "prefect\\.settings\\.profiles",
    OPEN + "zoneinfo\\._tzpath",
    LOCALE + "regex\\._main",
    LOCALE + "torch\\._inductor\\.cpp_builder",
]
FILTERED = [
    (Pandas4Warning, "The 'mode.chained_assignment' option is deprecated"),
    (Pandas4Warning, "The inplace keyword in DataFrame.dropna is deprecated"),
    (DeprecationWarning, "numpy.core is deprecated"),
    (DeprecationWarning, "Call to deprecated function 'Dependency'"),
    (DeprecationWarning, "Use of deprecated class 'DependencyKwarg'"),
    (SyntaxWarning, "invalid escape sequence"),
    (EncodingWarning, "'encoding' argument not specified"),
    (EncodingWarning, "UTF-8 Mode affects locale.getpreferredencoding"),
]


def test_only_the_listed_warnings_are_ignored() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    filters = pyproject["tool"]["pytest"]["ini_options"]["filterwarnings"]
    assert filters == ["error", IGNORED, *EVIDENTLY_IGNORED, *ENCODING_IGNORED]


def test_our_own_code_never_uses_noload() -> None:
    hits = [p for p in (ROOT / "src").rglob("*.py") if "noload" in p.read_text(encoding="utf-8")]
    assert hits == []


def test_the_filter_is_removed_once_mlflow_ships_its_fix() -> None:
    installed = Version(importlib.metadata.version("mlflow"))
    assert installed <= Version("3.18.0"), (
        f"MLflow {installed} may include mlflow/mlflow#27467: remove D-067's filter and rerun"
    )


@pytest.mark.parametrize(("category", "message"), FILTERED, ids=[m for _, m in FILTERED])
def test_a_filtered_warning_from_our_code_is_still_an_error(
    category: type[Warning], message: str
) -> None:
    with pytest.raises(category, match=message):
        warnings.warn(message, category, stacklevel=1)
