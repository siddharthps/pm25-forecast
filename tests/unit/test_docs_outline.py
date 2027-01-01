"""Each page covers the decisions its row in OUTLINE.md lists, in words (D-116, D-117, D-118).

The table's "Built on" column names each page's decisions, with ranges such as "D-030 to D-034".
Every one must exist in DECISIONS.md. Pages name no decision ID: a reader can't look one up. So
`PHRASES` gives, for each (page, decision) pair, a phrase the page must contain, matched after
whitespace, emphasis and backticks are flattened. Pairs not written yet are in `NOT_YET_COVERED`
and fail strictly: the list can only shrink. A phrase shows the decision is on the page; whether
the page explains it well is a review. Only `docs/v1.md` may name an earlier version.
"""

import re
import tomllib

import pytest

from tests.repo_config import ROOT

OUTLINE = ROOT / "notes" / "OUTLINE.md"
DECISIONS = ROOT / "notes" / "DECISIONS.md"
V1_PAGE = "docs/v1.md"
VERSION_NAME = re.compile(r"\bv[12]\b(?!\.\d)", re.IGNORECASE)
RANGE = re.compile(r"D-(\d{3}) to D-(\d{3})")
DECISION_ID = re.compile(r"D-\d{3}")

NOT_YET_COVERED: dict[str, set[str]] = {}

PHRASES: dict[str, dict[str, str]] = {
    "docs/forecast.md": {
        "D-005": "One model is pooled across all monitors",
        "D-008": "The split is by time",
        "D-009": "The headline metric is the mean absolute error",
        "D-010": "The choice is a rule",
        "D-019": "The run starts at 06:00 Chicago time on day D and forecasts D+1",
        "D-045": "A win is a verdict, not a gap",
    },
    "docs/data.md": {
        "D-004": "AQS can't drive a live forecast",
        "D-006": "rules were fixed before any candidate's data was fetched",
        "D-030": "Only Phoenix passed every rule",
        "D-031": "Raw data is kept as received",
        "D-032": "Labels are built from its hourly data, not its daily summaries",
        "D-033": "A validation report on every source",
        "D-034": "The daily record's edge cases",
        "D-051": "takes the archive's oldest fixed offset",
        "D-052": "Open-Meteo's CAMS history is stitched",
        "D-053": "the daily job saves CAMS's forecast as issued",
        "D-054": "except those that need outside site records",
        "D-064": "Known at the issue time means published strictly before it",
        "D-077": "AirNow against AQS",
        "D-106": "Site-days without a label in 2025",
        "D-112": "The test year's inputs",
    },
    "docs/models.md": {
        "D-007": "training rows carry the reanalysis weather of D+1",
        "D-008": "Rolling-origin cross-validation",
        "D-009": "Pooled MAE in µg/m³",
        "D-010": "The selection rule chose",
        "D-045": "each gap's interval comes from a circular bootstrap",
        "D-062": "What every model sees",
        "D-065": "The exam rows",
        "D-072": "Tuning is nested in time",
        "D-073": "within one paired standard error",
        "D-074": "Some winners sat at the edge of their grid",
        "D-075": "the latest training year decides when to stop",
        "D-076": "Each block is a causal dilated filter",
        "D-078": "calendar-day blocks",
        "D-081": "A model of the leader's own rank never displaces it",
        "D-112": "so the test can't become a second selection",
    },
    "docs/live.md": {
        "D-042": "scored once, on the second morning after it",
        "D-044": "The record is split by forecaster",
    },
    "docs/how-it-runs.md": {
        "D-011": "with a create-only write",
        "D-012": "only then publishes derived JSON to the public bucket",
        "D-013": "retraining stays a decision a person makes",
        "D-018": "in Terraform, except the budget",
        "D-019": "starts the flow at 06:00 Chicago time",
        "D-024": "The pipeline holds no AWS key",
        "D-025": "AirNow values are labelled preliminary",
        "D-028": "The public one serves objects to anyone but lists them to no one",
        "D-036": "with the area's value at its highest monitor",
        "D-040": "Prefect's identity token is exchanged for a role",
        "D-041": "starts a small Lambda twice each morning",
        "D-042": "on the second morning after it",
        "D-048": "mutmut changes the code of every module",
        "D-059": "(leakage, at most once, validation, scoring, the watchdog)",
        "D-066": "Only a deliberate promote --apply changes it",
        "D-082": "run as one more fold for 2025",
        "D-083": "builds the day's feature rows with the training code and keeps them once",
        "D-084": "persistence is issued instead",
        "D-086": "using Evidently, with thresholds set once",
        "D-087": "on the days the model issued",
        "D-088": "the full report stays private and a verdict goes public",
        "D-089": "an attempt marker is written before each action",
        "D-100": "the pipeline may only put JSON there and list it",
        "D-110": "Untested only when it is pure wiring",
        "D-111": "The whole list was sorted once",
    },
    "docs/limits.md": {
        "D-052": "The test's CAMS bar is stronger than CAMS was live",
        "D-083": "The model's first live windows used stand-in inputs",
        "D-104": "It is not evaluated",
        "D-106": "Some test site-days have no label",
    },
    "docs/v1.md": {
        "D-002": "The old code isn't linked from here",
        "D-008": "Split by time: rolling-origin cross-validation",
        "D-010": "selection rule fixed before any result",
        "D-019": "A forecast at 06:00 for D+1, saved before it goes public",
        "D-116": "This is the only page about the first version",
    },
}


def expand(cell: str) -> list[str]:
    ids = {
        f"D-{n:03d}"
        for first, last in RANGE.findall(cell)
        for n in range(int(first), int(last) + 1)
    }
    ids |= set(DECISION_ID.findall(RANGE.sub("", cell)))
    return sorted(ids)


def outline_rows() -> dict[str, list[str]]:
    rows = {}
    for line in OUTLINE.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 6 and re.fullmatch(r"`docs/[\w-]+\.md`", cells[1]):
            rows[cells[1].strip("`")] = expand(cells[4])
    return rows


def flatten(text: str) -> str:
    return " ".join(re.sub(r"[*`]", "", text).split())


def covers(text: str, phrase: str) -> bool:
    return flatten(phrase) in flatten(text)


def _pairs() -> list[object]:
    params: list[object] = []
    for page, decisions in outline_rows().items():
        for decision in decisions:
            marks = []
            if decision in NOT_YET_COVERED.get(page, set()):
                marks = [pytest.mark.xfail(strict=True, reason="not written yet (#34)")]
            params.append(pytest.param(page, decision, marks=marks, id=f"{page}-{decision}"))
    return params


def _public_pages() -> list[str]:
    pages = [page.relative_to(ROOT).as_posix() for page in sorted((ROOT / "docs").rglob("*.md"))]
    return [*pages, "README.md"]


def test_expand_reads_ranges_lists_and_words() -> None:
    assert expand("D-030 to D-032, D-051, D-064") == ["D-030", "D-031", "D-032", "D-051", "D-064"]
    assert expand("SPEC § Out of scope, D-052") == ["D-052"]
    assert expand("all below") == []


def test_the_outline_lists_every_page_of_the_nav() -> None:
    nav = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]["nav"]
    in_nav = {f"docs/{page}" for item in nav for page in item.values()}
    assert set(outline_rows()) == in_nav
    assert all((ROOT / page).is_file() for page in in_nav)


def test_every_listed_decision_exists() -> None:
    headings = set(re.findall(r"^## (D-\d{3}) ", DECISIONS.read_text(encoding="utf-8"), re.M))
    listed = {decision for decisions in outline_rows().values() for decision in decisions}
    assert listed - headings == set()


def test_every_outline_pair_has_a_phrase_or_is_not_yet_covered() -> None:
    wanted = {(page, d) for page, decisions in outline_rows().items() for d in decisions}
    phrased = {(page, d) for page, phrases in PHRASES.items() for d in phrases}
    pending = {(page, d) for page, decisions in NOT_YET_COVERED.items() for d in decisions}
    assert phrased & pending == set()
    assert phrased | pending == wanted


@pytest.mark.parametrize(("page", "decision"), _pairs())
def test_each_page_covers_its_decisions(page: str, decision: str) -> None:
    text = (ROOT / page).read_text(encoding="utf-8")
    assert covers(text, PHRASES[page][decision])


def test_covers_ignores_wrapping_emphasis_and_code_marks() -> None:
    assert covers("A **win** is a\n  verdict", "A win is a verdict")
    assert covers("a deliberate\n`promote --apply`", "a deliberate promote --apply")
    assert not covers("A win is a gap", "A win is a verdict")


@pytest.mark.parametrize("page", _public_pages())
def test_no_page_names_a_decision_id(page: str) -> None:
    assert DECISION_ID.findall((ROOT / page).read_text(encoding="utf-8")) == []


def test_only_the_v1_page_names_an_earlier_version() -> None:
    naming = {
        page
        for page in _public_pages()
        if VERSION_NAME.search((ROOT / page).read_text(encoding="utf-8"))
    }
    assert naming <= {V1_PAGE}


def test_the_version_pattern_spares_version_numbers() -> None:
    assert VERSION_NAME.search("how v2 avoids it")
    assert VERSION_NAME.search("V1's split")
    assert not VERSION_NAME.search("Zensical v1.2.0")
    assert not VERSION_NAME.search("uv12")
