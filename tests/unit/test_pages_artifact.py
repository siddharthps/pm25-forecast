"""The Pages artifact: the live page at the root, the report in report/ only when on (#82).

Real files in `tmp_path`; the report's build (drawing, Zensical) runs through a fake `run`, and
for real in CI's docs job as a dry run.
"""

import hashlib
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from airwatch.devtools import pages_artifact as pa

PAGE = {
    "index.html": b"<!doctype html>\r\n<p>page</p>\n",
    "app.js": b"x=1\n",
    "style.css": b"a{}",
    "basemap.json": b"{}\n",
}


def _site(tmp_path: Path) -> Path:
    site = tmp_path / "site"
    site.mkdir()
    for name, data in PAGE.items():
        (site / name).write_bytes(data)
    return site


def _report(tmp_path: Path) -> Path:
    report = tmp_path / "site_build"
    (report / "models").mkdir(parents=True)
    (report / "index.html").write_bytes(b"<p>report</p>")
    (report / "models" / "index.html").write_bytes(b"<p>models</p>")
    return report


def test_switched_off_it_holds_exactly_the_page_files_byte_for_byte(tmp_path: Path) -> None:
    out = tmp_path / "_site"
    pa.assemble(out, _site(tmp_path), report=None)
    assert {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*")} == PAGE


def test_switched_on_it_adds_the_report_under_report_only(tmp_path: Path) -> None:
    site = _site(tmp_path)
    off, on = tmp_path / "off", tmp_path / "on"
    pa.assemble(off, site, report=None)
    pa.assemble(on, site, report=_report(tmp_path))
    assert pa.compare(pa.manifest(off), pa.manifest(on), added_under="report") == []
    assert set(pa.manifest(on)) - set(pa.manifest(off)) == {
        "report/index.html",
        "report/models/index.html",
    }
    assert (on / "report" / "models" / "index.html").read_bytes() == b"<p>models</p>"


def test_manifest_is_each_files_sha256_by_posix_path_and_ignores_times(tmp_path: Path) -> None:
    out = tmp_path / "_site"
    pa.assemble(out, _site(tmp_path), report=_report(tmp_path))
    before = pa.manifest(out)
    (out / "app.js").touch()
    assert pa.manifest(out) == before
    assert before["report/models/index.html"] == hashlib.sha256(b"<p>models</p>").hexdigest()
    assert list(before) == sorted(before)


def test_compare_names_every_removed_changed_and_added_file() -> None:
    old = {"a": "1", "b": "2", "c": "3"}
    new = {"a": "1", "b": "9", "d": "4", "report/x": "5"}
    assert pa.compare(old, new) == [
        "changed: b",
        "removed: c",
        "added: d",
        "added: report/x",
    ]
    assert pa.compare(old, new, added_under="report") == ["changed: b", "removed: c", "added: d"]


def test_added_under_means_inside_that_folder_not_a_name_that_starts_alike() -> None:
    assert pa.compare({}, {"report.html": "1", "reports/x": "2"}, added_under="report") == [
        "added: report.html",
        "added: reports/x",
    ]


def test_a_changed_file_under_the_allowed_folder_is_still_reported() -> None:
    old = {"report/x": "1"}
    assert pa.compare(old, {"report/x": "2"}, added_under="report") == ["changed: report/x"]
    assert pa.compare(old, {}, added_under="report") == ["removed: report/x"]


def test_it_refuses_an_output_folder_that_already_holds_files(tmp_path: Path) -> None:
    out = tmp_path / "_site"
    out.mkdir()
    (out / "old.html").write_bytes(b"")
    with pytest.raises(pa.PagesArtifactError, match=r"^_site is not empty$"):
        pa.assemble(out, _site(tmp_path), report=None)
    assert [p.name for p in out.iterdir()] == ["old.html"]


def test_an_empty_output_folder_is_fine(tmp_path: Path) -> None:
    out = tmp_path / "_site"
    out.mkdir()
    pa.assemble(out, _site(tmp_path), report=None)
    assert set(pa.manifest(out)) == set(PAGE)


def test_it_refuses_a_missing_page_file_and_writes_nothing(tmp_path: Path) -> None:
    site = _site(tmp_path)
    (site / "app.js").unlink()
    out = tmp_path / "_site"
    with pytest.raises(pa.PagesArtifactError, match=r"^the page has no app\.js$"):
        pa.assemble(out, site, report=None)
    assert not out.exists()


def test_it_refuses_a_report_without_its_front_page_and_writes_nothing(tmp_path: Path) -> None:
    report = _report(tmp_path)
    (report / "index.html").unlink()
    out = tmp_path / "_site"
    with pytest.raises(pa.PagesArtifactError, match=r"^the report build has no index\.html$"):
        pa.assemble(out, _site(tmp_path), report=report)
    assert not out.exists()


def test_only_the_page_files_are_copied_from_site(tmp_path: Path) -> None:
    site = _site(tmp_path)
    (site / "notes.md").write_bytes(b"private")
    out = tmp_path / "_site"
    pa.assemble(out, site, report=None)
    assert set(pa.manifest(out)) == set(PAGE)


class _Runner:
    """A fake `subprocess.run`: records each command; Zensical's writes a front page."""

    def __init__(self, root: Path, fail: str | None = None) -> None:
        self.root = root
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, cmd: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert kwargs["cwd"] == self.root
        assert kwargs["check"] is False
        self.calls.append(list(cmd))
        step = cmd[2]
        if step == self.fail:
            return subprocess.CompletedProcess(cmd, 1)
        if step == "zensical":
            (self.root / "site_build").mkdir()
            (self.root / "site_build" / "index.html").write_bytes(b"<p>report</p>")
        return subprocess.CompletedProcess(cmd, 0)


def test_the_report_is_drawn_then_built_strictly_from_a_clean_folder(tmp_path: Path) -> None:
    stale = tmp_path / "site_build" / "old.html"
    stale.parent.mkdir()
    stale.write_bytes(b"stale")
    run = _Runner(tmp_path)
    built = pa.build_report(tmp_path, run=run)
    assert run.calls == [
        [sys.executable, "-m", "airwatch.evaluation.draw"],
        [sys.executable, "-m", "zensical", "build", "--strict"],
    ]
    assert built == tmp_path / "site_build"
    assert not stale.exists()


@pytest.mark.parametrize(
    ("fail", "message", "steps"),
    [
        ("airwatch.evaluation.draw", "drawing the charts failed", 1),
        ("zensical", "the strict docs build failed", 2),
    ],
)
def test_a_failed_step_stops_the_report(
    tmp_path: Path, fail: str, message: str, steps: int
) -> None:
    run = _Runner(tmp_path, fail=fail)
    with pytest.raises(pa.PagesArtifactError, match=f"^{message} \\(exit 1\\)$"):
        pa.build_report(tmp_path, run=run)
    assert len(run.calls) == steps


def _main_in(tmp_path: Path, argv: list[str], monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.chdir(tmp_path)
    return pa.main(argv)


def test_main_build_off_writes_the_page_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _site(tmp_path)
    monkeypatch.setattr(pa, "build_report", lambda _root: pytest.fail("built the report"))
    assert _main_in(tmp_path, ["build", "--out", "_site", "--report", "false"], monkeypatch) == 0
    assert set(pa.manifest(tmp_path / "_site")) == set(PAGE)


def test_main_build_on_adds_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _site(tmp_path)
    report = _report(tmp_path)
    seen: list[Path] = []

    def built(root: Path) -> Path:
        seen.append(root)
        return report

    monkeypatch.setattr(pa, "build_report", built)
    assert _main_in(tmp_path, ["build", "--out", "_site", "--report", "true"], monkeypatch) == 0
    assert seen == [Path()]
    assert "report/models/index.html" in pa.manifest(tmp_path / "_site")


def test_main_build_needs_the_switch_spelled_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for argv in (["build", "--out", "_site"], ["build", "--out", "_site", "--report", "on"]):
        with pytest.raises(SystemExit) as stopped:
            _main_in(tmp_path, argv, monkeypatch)
        assert stopped.value.code == 2


def test_main_build_reports_a_refusal_by_its_own_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _site(tmp_path)
    (tmp_path / "_site").mkdir()
    (tmp_path / "_site" / "x").write_bytes(b"")
    assert _main_in(tmp_path, ["build", "--out", "_site", "--report", "false"], monkeypatch) == 2
    assert capsys.readouterr().err == "_site is not empty\n"


def test_main_compare_passes_only_additions_under_the_allowed_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    site = _site(tmp_path)
    pa.assemble(tmp_path / "off", site, report=None)
    pa.assemble(tmp_path / "on", site, report=_report(tmp_path))
    allowed = ["compare", "off", "on", "--added-under", "report"]
    assert _main_in(tmp_path, allowed, monkeypatch) == 0
    assert capsys.readouterr().out == "same files, except added under report/\n"
    assert _main_in(tmp_path, ["compare", "off", "on"], monkeypatch) == 1
    assert capsys.readouterr().out == "added: report/index.html\nadded: report/models/index.html\n"
    assert _main_in(tmp_path, ["compare", "off", "off"], monkeypatch) == 0
    assert capsys.readouterr().out == "same files\n"


def test_main_manifest_prints_hash_and_path_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pa.assemble(tmp_path / "_site", _site(tmp_path), report=None)
    assert _main_in(tmp_path, ["manifest", "_site"], monkeypatch) == 0
    lines = capsys.readouterr().out.splitlines()
    names = ["app.js", "basemap.json", "index.html", "style.css"]
    assert [line.split("  ")[1] for line in lines] == names
    assert lines[0] == f"{pa.manifest(tmp_path / '_site')['app.js']}  app.js"


def test_it_makes_the_output_folders_parents_as_the_workflow_needs(tmp_path: Path) -> None:
    out = tmp_path / "_site" / "pm25-forecast"
    pa.assemble(out, _site(tmp_path), report=None)
    assert set(pa.manifest(out)) == set(PAGE)


@pytest.mark.parametrize("folder", ["boX", "boX/"])
def test_the_allowed_folder_may_be_written_with_its_trailing_slash(folder: str) -> None:
    old = {"a": "1"}
    new = {"a": "1", "boX/page.html": "2", "boX.html": "3"}
    assert pa.compare(old, new, added_under=folder) == ["added: boX.html"]


def test_main_compare_names_the_allowed_folder_once_with_its_slash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    site = _site(tmp_path)
    pa.assemble(tmp_path / "off", site, report=None)
    pa.assemble(tmp_path / "on", site, report=_report(tmp_path))
    for folder in ("report", "report/"):
        argv = ["compare", "off", "on", "--added-under", folder]
        assert _main_in(tmp_path, argv, monkeypatch) == 0
        assert capsys.readouterr().out == "same files, except added under report/\n"


@pytest.mark.parametrize(
    "argv",
    [[], ["build", "--report", "false"]],
    ids=["no command", "build without --out"],
)
def test_main_refuses_a_missing_command_or_output_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    _site(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        _main_in(tmp_path, argv, monkeypatch)
    assert stopped.value.code == 2
    assert list(tmp_path.iterdir()) == [tmp_path / "site"]
