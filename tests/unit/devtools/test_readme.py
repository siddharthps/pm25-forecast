"""The README's figures are written by the pipeline, never typed (D-122).

The README has no macros, so `airwatch.devtools.readme` writes its tables between markers from
`results/`. These tests fail on a stale block, on a number typed outside the blocks and on a
quickstart command that DEVELOPMENT.md, the commands' one home, doesn't have.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from airwatch.devtools import readme
from airwatch.errors import ReportableError
from tests.repo_config import ROOT

README = (ROOT / "README.md").read_text(encoding="utf-8")
SHELL = re.compile(r"```bash\n(.*?)```", re.DOTALL)


@pytest.fixture
def results() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((ROOT / readme.RESULTS).read_text(encoding="utf-8"))
    return loaded


@pytest.fixture
def bad_air() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((ROOT / readme.BAD_AIR).read_text(encoding="utf-8"))
    return loaded


def test_the_committed_readme_matches_results() -> None:
    assert readme.fill(README, readme.load(ROOT)) == README


def test_the_readme_shows_every_block_once() -> None:
    assert sorted(readme.names(README)) == ["bad_air", "design", "live", "models", "test"]


def test_no_number_is_typed_outside_the_blocks() -> None:
    assert readme.typed_numbers(README) == []


def test_a_typed_number_is_named_with_its_line() -> None:
    text = "Uses S3 and ERA5 at 06:00.\n\nOff by 2.48 on average.\n"
    assert readme.typed_numbers(text) == [(3, "2.48")]


def test_numbers_in_a_block_and_in_shell_commands_are_not_typed_prose() -> None:
    text = "<!-- results:test -->\n9.99\n<!-- /results -->\n\n```bash\nFLAG=1 run\n```\n"
    assert readme.typed_numbers(text) == []


def test_a_number_in_any_other_code_block_is_typed() -> None:
    assert readme.typed_numbers("```text\n42\n```\n") == [(2, "42")]


def test_a_changed_result_changes_its_block(
    results: dict[str, Any], bad_air: dict[str, Any]
) -> None:
    results["test_vs"]["cams"]["mae"] = 77.25
    filled = readme.fill(README, readme.blocks(results, bad_air))
    assert filled != README
    assert "| CAMS | 77.25 |" in filled


def test_the_test_block_quotes_each_gap_interval_and_verdict(
    results: dict[str, Any], bad_air: dict[str, Any]
) -> None:
    results["test_vs"]["climatology"] = {
        "mae": 3.0,
        "gap": -0.5,
        "ci_low": -1.25,
        "ci_high": 0.1,
        "verdict": "no clear difference",
    }
    block = readme.blocks(results, bad_air)["test"]
    assert "| Climatology | 3.00 | -0.50 | -1.25 to 0.10 | no clear difference |" in block


def test_a_pending_result_says_so(results: dict[str, Any], bad_air: dict[str, Any]) -> None:
    pending = copy.deepcopy(results)
    pending["headline"]["test_mae"] = None
    pending["test_vs"]["cams"] = dict.fromkeys(results["test_vs"]["cams"])
    block = readme.blocks(pending, bad_air)["test"]
    assert "***(pending)* µg/m³**" in block
    cams = next(row for row in block.splitlines() if row.startswith("| CAMS |"))
    assert cams.count("*(pending)*") == 5
    assert "None" not in block


def test_the_models_block_marks_the_headline_and_only_it(
    results: dict[str, Any], bad_air: dict[str, Any]
) -> None:
    results["headline"]["model"] = "ridge"
    bad_air["bars"].append({"forecaster": "ridge", "called": 0})
    rows = readme.blocks(results, bad_air)["models"].splitlines()
    assert [row for row in rows if "**" in row] == ["| **Ridge** (chosen) | 2.71 | 0.21 |"]


def test_an_unknown_block_is_refused() -> None:
    with pytest.raises(ReportableError, match="no such block: nope"):
        readme.fill("<!-- results:nope -->\n<!-- /results -->\n", {"test": "x"})


def test_an_unclosed_block_is_refused() -> None:
    with pytest.raises(ReportableError, match="marker"):
        readme.fill("<!-- results:test -->\nold\n", {"test": "x"})


@pytest.fixture
def page(tmp_path: Path) -> Path:
    (tmp_path / "results").mkdir()
    for name in (readme.RESULTS, readme.BAD_AIR):
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    path = tmp_path / "README.md"
    path.write_bytes(b"# T\n\n<!-- results:test -->\nold\n<!-- /results -->\n")
    return path


def test_main_works_on_the_current_folder(page: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(page.parent)
    assert readme.main([]) == 0
    assert b"old" not in page.read_bytes()


def test_main_refuses_a_broken_readme_and_leaves_it(
    page: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = b"<!-- results:nope -->\nold\n<!-- /results -->\n"
    page.write_bytes(broken)
    assert readme.main(["--root", str(page.parent)]) == 1
    assert page.read_bytes() == broken
    shown = capsys.readouterr()
    assert "nope" in shown.err
    assert shown.out == ""


def test_main_writes_then_finds_nothing_to_change(
    page: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert readme.main(["--root", str(tmp_path), "--check"]) == 1
    assert b"old" in page.read_bytes()
    shown = capsys.readouterr()
    assert "README.md" in shown.err
    assert shown.out == ""
    assert readme.main(["--root", str(tmp_path)]) == 0
    written = page.read_bytes()
    assert b"old" not in written
    assert b"\r\n" not in written
    assert readme.main(["--root", str(tmp_path), "--check"]) == 0
    assert "up to date" in capsys.readouterr().out


def test_the_quickstart_uses_only_commands_from_development_md() -> None:
    dev = (ROOT / "DEVELOPMENT.md").read_text(encoding="utf-8")
    commands = [
        line.split("  #")[0].strip()
        for block in SHELL.findall(README)
        for line in block.splitlines()
        if line.strip()
    ]
    own = [c for c in commands if not c.startswith(("git clone ", "cd "))]
    assert own, "the README has no quickstart"
    assert [c for c in own if c not in dev] == []
