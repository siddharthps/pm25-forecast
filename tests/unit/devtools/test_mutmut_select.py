"""Choosing mutmut's mutants by module, with `pyproject.toml` left as committed (#248, D-048).

- A listed path becomes the name pattern mutmut matches with `fnmatch`: it keeps every mutant of
  that module and none of another listed module's, even one whose name starts the same
  (`drift` and `drift_job`).
- An empty choice is the whole list; a path not in `only_mutate` is refused before mutmut starts.
- `mutmut results` lists every module's unkilled mutants, unrun ones as "not checked", so the
  summary keeps only the chosen modules' lines.
"""

import fnmatch
import tomllib
from pathlib import Path

import pytest

from airwatch.devtools import mutmut_select
from airwatch.devtools.mutmut_select import MutmutSelectError

ROOT = Path(__file__).resolve().parents[3]
LISTED = tuple(
    tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mutmut"][
        "only_mutate"
    ]
)
DRIFT = "src/airwatch/monitoring/drift.py"
DRIFT_JOB = "src/airwatch/monitoring/drift_job.py"


def _dotted(path: str) -> str:
    return path.removeprefix("src/").removesuffix(".py").replace("/", ".")


def _names(path: str) -> tuple[str, str]:
    """A function's and a method's mutant name, as mutmut 3.9.0 writes them."""
    module = _dotted(path)
    return f"{module}.x_run__mutmut_1", f"{module}.xǁRuleǁcheck__mutmut_2"


def test_a_path_becomes_its_modules_name_pattern() -> None:
    assert mutmut_select.pattern(DRIFT) == "airwatch.monitoring.drift.*"


def test_drifts_pattern_keeps_its_own_mutants_and_not_drift_jobs() -> None:
    """#239's run: `drift.py`'s survivors, beside a module whose name starts the same."""
    kept = mutmut_select.pattern(DRIFT)
    assert fnmatch.fnmatch("airwatch.monitoring.drift.x__middle__mutmut_3", kept)
    assert fnmatch.fnmatch("airwatch.monitoring.drift.x_report__mutmut_11", kept)
    assert not fnmatch.fnmatch("airwatch.monitoring.drift_job.x_main__mutmut_1", kept)


def test_each_listed_modules_pattern_matches_only_its_own_mutants() -> None:
    assert DRIFT in LISTED
    assert DRIFT_JOB in LISTED
    for path in LISTED:
        kept = mutmut_select.pattern(path)
        for other in LISTED:
            for name in _names(other):
                assert fnmatch.fnmatch(name, kept) == (other == path), (path, name)


def test_an_empty_choice_is_the_whole_list() -> None:
    assert mutmut_select.patterns("", LISTED) == ()


@pytest.mark.parametrize("chosen", [" ", " \n ", ",", " , "])
def test_a_choice_of_only_separators_is_refused(chosen: str) -> None:
    """The job's limit is 360 min only for an empty choice: a blank one would run the whole
    list under the 90-min limit."""
    with pytest.raises(MutmutSelectError, match=r"^the choice names no path: leave it empty"):
        mutmut_select.patterns(chosen, LISTED)


def test_paths_may_be_split_by_spaces_commas_or_lines_and_keep_their_order() -> None:
    chosen = f"{DRIFT_JOB}, {DRIFT}\n{DRIFT_JOB}"
    assert mutmut_select.patterns(chosen, LISTED) == (
        "airwatch.monitoring.drift_job.*",
        "airwatch.monitoring.drift.*",
    )


def test_every_path_not_in_the_list_is_refused_by_name() -> None:
    chosen = f"src/airwatch/monitoring/drfit.py {DRIFT} src/airwatch/monitoring/drift"
    with pytest.raises(
        MutmutSelectError,
        match=(
            r"^not in pyproject.toml's only_mutate: src/airwatch/monitoring/drfit.py, "
            r"src/airwatch/monitoring/drift$"
        ),
    ):
        mutmut_select.patterns(chosen, LISTED)


def _results(*names: str) -> list[str]:
    return [f"    {name}: survived" for name in names]


def test_the_whole_list_keeps_every_results_line() -> None:
    lines = _results(*_names(DRIFT), *_names(DRIFT_JOB))
    assert mutmut_select.keep(lines, ()) == lines


def test_a_choice_keeps_only_its_modules_results_lines() -> None:
    drift_lines = _results(*_names(DRIFT))
    lines = [*drift_lines, *_results(*_names(DRIFT_JOB)), "    other.x_f__mutmut_1: not checked"]
    assert mutmut_select.keep(lines, (mutmut_select.pattern(DRIFT),)) == drift_lines


def test_a_line_that_is_not_a_mutants_is_dropped_from_a_choice() -> None:
    lines = ["", "not a mutant line", *_results(_names(DRIFT)[0])]
    assert mutmut_select.keep(lines, (mutmut_select.pattern(DRIFT),)) == lines[2:]


def _pyproject(tmp_path: Path, listed: tuple[str, ...]) -> Path:
    path = tmp_path / "pyproject.toml"
    entries = ", ".join(f'"{p}"' for p in listed)
    path.write_text(f"[tool.mutmut]\nonly_mutate = [{entries}]\n", encoding="utf-8")
    return path


def test_the_patterns_command_prints_one_per_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MUTMUT_MODULES", f"{DRIFT} {DRIFT_JOB}")
    pyproject = _pyproject(tmp_path, (DRIFT, DRIFT_JOB))
    assert mutmut_select.main(["patterns", "--pyproject", str(pyproject)]) == 0
    out = capsys.readouterr().out
    assert out == "airwatch.monitoring.drift.*\nairwatch.monitoring.drift_job.*\n"


def test_a_refused_choice_exits_2_and_says_why_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MUTMUT_MODULES", DRIFT_JOB)
    assert mutmut_select.main(["patterns", "--pyproject", str(_pyproject(tmp_path, (DRIFT,)))]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"not in pyproject.toml's only_mutate: {DRIFT_JOB}\n"


@pytest.mark.parametrize(
    ("chosen", "expected"),
    [
        ("", "Modules: the whole only_mutate list (2)\n"),
        (DRIFT, f"Modules: {DRIFT}\n"),
    ],
    ids=["whole-list", "a-choice"],
)
def test_the_describe_command_names_the_modules_mutated(
    chosen: str,
    expected: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MUTMUT_MODULES", chosen)
    pyproject = _pyproject(tmp_path, (DRIFT, DRIFT_JOB))
    assert mutmut_select.main(["describe", "--pyproject", str(pyproject)]) == 0
    assert capsys.readouterr().out == expected


def test_the_filter_command_keeps_the_chosen_modules_lines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MUTMUT_MODULES", DRIFT)
    drift_lines = _results(*_names(DRIFT))
    lines = [*drift_lines, *_results(*_names(DRIFT_JOB))]
    monkeypatch.setattr("sys.stdin", _Lines(lines))
    pyproject = _pyproject(tmp_path, (DRIFT, DRIFT_JOB))
    assert mutmut_select.main(["filter", "--pyproject", str(pyproject)]) == 0
    assert capsys.readouterr().out == "".join(f"{line}\n" for line in drift_lines)


class _Lines:
    def __init__(self, lines: list[str]) -> None:
        self.text = "".join(f"{line}\n" for line in lines)

    def read(self) -> str:
        return self.text
