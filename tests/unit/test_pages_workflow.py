"""The Pages workflow keeps both switches and publishes only the page, plus the report when on.

The go-live gate (#14, T7; D-025, D-036) decides whether anything deploys; the report's switch
(#82, D-096), committed in pages.yml, decides whether the write-up is built into `report/`. Until
the owner's go after T28 it is off, and the artifact is the page's three files alone.

The generic rules (actions pinned to SHAs, a read-only default token) are checked for every
workflow in test_ci_config.py.
"""

import tomllib
from typing import Any

from airwatch.devtools.pages_artifact import PAGE_FILES
from tests.repo_config import ROOT, triggers, workflow

SWITCH = "REPORT_LIVE"
LIVE_URL = "https://siddharthps.github.io/pm25-forecast/"
BACK_LINK = "/pm25-forecast/"
OUT = "_site/pm25-forecast"
REPORT_LINK = 'href="report/"'
PAGE_PATHS = ["site/**", ".github/workflows/pages.yml"]
REPORT_PATHS = [
    "docs/**",
    "results/**",
    "zensical.toml",
    "src/airwatch/**",
    "pyproject.toml",
    "uv.lock",
]
BUILDER = "uv run --frozen python -m airwatch.devtools.pages_artifact"
BUILD = f'{BUILDER} build --out {OUT} --report "$REPORT_LIVE"'
DRY_RUN = [
    f'{BUILDER} build --out "$RUNNER_TEMP/page_only" --report false',
    f"{BUILDER} build --out {OUT} --report true",
    f'{BUILDER} compare "$RUNNER_TEMP/page_only" {OUT} --added-under report',
]


def _load() -> dict[Any, Any]:
    return workflow("pages.yml")


def _report_on() -> bool:
    value = _load()["env"][SWITCH]
    assert value in {"true", "false"}, f"{SWITCH} is spelled out as the string true or false"
    return bool(value == "true")


def _step(steps: list[dict[str, Any]], uses: str) -> dict[str, Any]:
    found = [s for s in steps if str(s.get("uses", "")).startswith(uses + "@")]
    assert len(found) == 1, f"exactly one {uses} step"
    return found[0]


def test_the_report_stays_off_until_the_owners_go_after_t28() -> None:
    assert _load()["env"] == {SWITCH: "false"}, "only the owner turns the report on (D-096)"


def test_it_runs_when_what_it_publishes_changes_or_on_request() -> None:
    on = triggers(_load())
    assert on["push"]["branches"] == ["main"]
    expected = PAGE_PATHS + (REPORT_PATHS if _report_on() else [])
    assert on["push"]["paths"] == expected, "the report's inputs start it exactly when it is on"
    assert "workflow_dispatch" in on
    assert "pull_request" not in on


def test_nothing_deploys_until_the_owner_turns_on_go_live() -> None:
    deploy = _load()["jobs"]["deploy"]
    assert deploy["if"] == "vars.PAGES_GO_LIVE == 'true'"
    assert deploy["needs"] == "build"


def test_only_the_deploy_job_can_write_to_pages() -> None:
    jobs = _load()["jobs"]
    assert jobs["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}
    assert "permissions" not in jobs["build"]


def test_the_artifact_is_built_by_the_one_builder_with_the_switch() -> None:
    steps = _load()["jobs"]["build"]["steps"]
    runs = [s["run"].strip() for s in steps if "run" in s]
    assert runs == ["uv sync --frozen --group docs", BUILD]
    upload = _step(steps, "actions/upload-pages-artifact")
    assert upload["with"] == {"path": OUT + "/"}


def test_links_are_checked_in_the_artifact_before_it_is_uploaded() -> None:
    steps = _load()["jobs"]["build"]["steps"]
    order = [str(s.get("uses", s.get("run", ""))) for s in steps]
    lychee = _step(steps, "lycheeverse/lychee-action")
    built = next(i for i, s in enumerate(order) if s.strip() == BUILD)
    upload = next(i for i, s in enumerate(order) if s.startswith("actions/upload-pages-artifact@"))
    assert built < steps.index(lychee) < upload
    assert "if" not in lychee, "the check runs with the switch on or off"


def test_ci_dry_runs_the_report_on_every_pr_with_the_same_link_check() -> None:
    docs = workflow("ci.yml")["jobs"]["docs"]["steps"]
    runs = [line.strip() for s in docs for line in str(s.get("run", "")).splitlines()]
    at = [runs.index(command) for command in DRY_RUN]
    assert at == sorted(at), "page only, then with the report, then the comparison"
    ci_lychee = _step(docs, "lycheeverse/lychee-action")
    pages_lychee = _step(_load()["jobs"]["build"]["steps"], "lycheeverse/lychee-action")
    assert ci_lychee == pages_lychee
    assert "--root-dir ${{ github.workspace }}/_site" in ci_lychee["with"]["args"]
    assert ci_lychee["with"]["args"].split()[-1] == "_site"
    assert docs.index(ci_lychee) > max(
        i for i, s in enumerate(docs) if "pages_artifact compare" in str(s.get("run", ""))
    )


def test_the_live_page_and_the_report_link_each_other_exactly_when_it_is_on() -> None:
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    nav = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]["nav"]
    back = [entry for entry in nav if BACK_LINK in entry.values()]
    assert (REPORT_LINK in page) is _report_on()
    assert (len(back) == 1) is _report_on()
    assert len(back) <= 1


def test_the_report_knows_its_address_under_the_live_page() -> None:
    project = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]
    assert project["site_url"] == LIVE_URL + "report/"


def test_the_page_files_are_the_ones_in_site() -> None:
    assert set(PAGE_FILES) == {p.name for p in (ROOT / "site").iterdir() if p.is_file()}, (
        "a new file in site/ must be added to the deploy on purpose"
    )
