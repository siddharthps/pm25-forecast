"""Each page cites the decisions its row in OUTLINE.md lists, and v1 has one page (D-116, D-117).

The table's "Built on" column names each page's decisions, with ranges such as "D-030 to D-034".
Every one must exist in DECISIONS.md and be cited on its page by its ID. Pairs not cited yet are
strict expected failures in `NOT_YET_CITED`: the list can only shrink, since a pair cited and
still listed fails. A citation is checked; whether the page explains the decision is a review.
Only `docs/v1.md` may name an earlier version.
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

NOT_YET_CITED: dict[str, set[str]] = {
    "docs/forecast.md": {"D-045"},
    "docs/data.md": {
        "D-004", "D-006", "D-030", "D-031", "D-032", "D-033", "D-034", "D-051", "D-052",
        "D-053", "D-054", "D-064", "D-077", "D-106", "D-112",
    },
    "docs/models.md": {
        "D-007", "D-008", "D-009", "D-010", "D-045", "D-062", "D-065", "D-072", "D-073",
        "D-074", "D-075", "D-076", "D-078", "D-081", "D-112",
    },
    "docs/live.md": {"D-042", "D-044"},
    "docs/how-it-runs.md": {
        "D-011", "D-012", "D-013", "D-018", "D-019", "D-024", "D-025", "D-028", "D-036",
        "D-040", "D-041", "D-042", "D-048", "D-059", "D-066", "D-082", "D-083", "D-084",
        "D-086", "D-087", "D-088", "D-089", "D-100", "D-110", "D-111",
    },
    "docs/limits.md": {"D-052", "D-083", "D-104", "D-106"},
    "docs/v1.md": {"D-002", "D-008", "D-010", "D-019", "D-116"},
}  # fmt: skip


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


def cites(text: str, decision: str) -> bool:
    return re.search(rf"(?<![\w-]){decision}(?!\d)", text) is not None


def _pairs() -> list[object]:
    params: list[object] = []
    for page, decisions in outline_rows().items():
        for decision in decisions:
            marks = []
            if decision in NOT_YET_CITED.get(page, set()):
                marks = [pytest.mark.xfail(strict=True, reason="not cited yet (#34)")]
            params.append(pytest.param(page, decision, marks=marks, id=f"{page}-{decision}"))
    return params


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


def test_the_not_yet_cited_list_names_only_outline_pairs() -> None:
    rows = outline_rows()
    stale = {
        (page, decision)
        for page, decisions in NOT_YET_CITED.items()
        for decision in decisions
        if decision not in rows.get(page, [])
    }
    assert stale == set()


@pytest.mark.parametrize(("page", "decision"), _pairs())
def test_each_page_cites_its_decisions(page: str, decision: str) -> None:
    assert cites((ROOT / page).read_text(encoding="utf-8"), decision)


def test_cites_matches_the_id_alone() -> None:
    assert cites("as D-045 says", "D-045")
    assert cites("(D-045)", "D-045")
    assert not cites("D-0451", "D-045")
    assert not cites("XD-045", "D-045")


def test_only_the_v1_page_names_an_earlier_version() -> None:
    pages = [*sorted((ROOT / "docs").rglob("*.md")), ROOT / "README.md"]
    naming = {
        page.relative_to(ROOT).as_posix()
        for page in pages
        if VERSION_NAME.search(page.read_text(encoding="utf-8"))
    }
    assert naming <= {V1_PAGE}


def test_the_version_pattern_spares_version_numbers() -> None:
    assert VERSION_NAME.search("how v2 avoids it")
    assert VERSION_NAME.search("V1's split")
    assert not VERSION_NAME.search("Zensical v1.2.0")
    assert not VERSION_NAME.search("uv12")
