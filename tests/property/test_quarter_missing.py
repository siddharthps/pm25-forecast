"""`aqs_quarter_missing` (#305) "must never" rules, as properties:

- per-agency work stays per-agency: another agency's quarters, however drawn, never change a
  site's items;
- the items always equal a brute-force statement of the rule: each AirNow-listed site's
  quarters, from its first, that a same-agency peer has and it hasn't.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.observations.sites import SITE_COORDS
from airwatch.validation.checks import Window, run_checks
from airwatch.validation.reference import Monitor, Reference
from tests.unit.validation.helpers import concat, frame, varying

PHOENIX = ZoneInfo("America/Phoenix")
FIRST_YEAR = 2024
N_QUARTERS = 8
AGENCY = {
    "040130019": "A",
    "040134005": "A",
    "040139812": "A",
    "040210001": "B",
    "040213015": "B",
}
SITES = tuple(AGENCY)
RULE = "aqs_quarter_missing"

Item = dict[str, str | int | float]

held = st.frozensets(st.integers(min_value=0, max_value=N_QUARTERS - 1), max_size=N_QUARTERS)
layouts = st.fixed_dictionaries(dict.fromkeys(SITES, held))
airnow_sets = st.frozensets(st.sampled_from(SITES))


def quarter_noon(q: int) -> datetime:
    year, k = FIRST_YEAR + q // 4, q % 4
    return datetime(year, 3 * k + 2, 15, 12, tzinfo=PHOENIX).astimezone(UTC)


def label(q: int) -> str:
    return f"{FIRST_YEAR + q // 4}-Q{q % 4 + 1}"


def items(layout: dict[str, frozenset[int]], airnow: frozenset[str]) -> tuple[Item, ...]:
    frames = [
        frame(varying(2), site=s, poc=3, method="182", start=quarter_noon(q))
        for s, qs in layout.items()
        for q in sorted(qs)
    ]
    df = concat(*frames) if frames else frame([], poc=3, method="182")
    reference = Reference(
        monitors=tuple(
            Monitor(s, 3, date(2010, 1, 1), None, *SITE_COORDS[s], "38060", "182", AGENCY[s])
            for s in SITES
        ),
        airnow_coords={s: (SITE_COORDS[s],) for s in airnow},
        city_cbsa="38060",
    )
    result = run_checks(
        df,
        window=Window(quarter_noon(0), quarter_noon(N_QUARTERS)),
        tz=PHOENIX,
        sites=SITES,
        now=quarter_noon(N_QUARTERS + 1),
        coverage_from="first_reading",
        reference=reference,
    )
    return result.finding(RULE).items


def brute_force(layout: dict[str, frozenset[int]], airnow: frozenset[str]) -> list[Item]:
    out: list[Item] = []
    for s in sorted(SITES):
        if s not in airnow or not layout[s]:
            continue
        peers = set().union(*(layout[p] for p in SITES if p != s and AGENCY[p] == AGENCY[s]))
        out += [
            {"site_id": s, "quarter": label(q), "agency": AGENCY[s]}
            for q in sorted(peers)
            if q >= min(layout[s]) and q not in layout[s]
        ]
    return out


def only(agency: str, found: tuple[Item, ...]) -> list[Item]:
    return [i for i in found if AGENCY[str(i["site_id"])] == agency]


@settings(deadline=None, max_examples=25)
@given(layout=layouts, other=layouts, airnow=airnow_sets)
def test_another_agencys_quarters_never_change_this_agencys_items(
    layout: dict[str, frozenset[int]],
    other: dict[str, frozenset[int]],
    airnow: frozenset[str],
) -> None:
    redrawn = {s: (other[s] if AGENCY[s] == "B" else layout[s]) for s in SITES}
    assert only("A", items(layout, airnow)) == only("A", items(redrawn, airnow))


@settings(deadline=None, max_examples=25)
@given(layout=layouts, airnow=airnow_sets)
def test_the_items_are_the_rule_stated_by_brute_force(
    layout: dict[str, frozenset[int]], airnow: frozenset[str]
) -> None:
    assert list(items(layout, airnow)) == brute_force(layout, airnow)


def test_an_empty_frame_names_nothing() -> None:
    assert items(dict.fromkeys(SITES, frozenset()), frozenset(SITES)) == ()


def test_the_layout_is_read_as_phoenix_quarters() -> None:
    """The drawn times sit mid-quarter, so the zone can't move one across an edge."""
    assert [label(q) for q in range(5)] == ["2024-Q1", "2024-Q2", "2024-Q3", "2024-Q4", "2025-Q1"]
    assert pd.Timestamp(quarter_noon(4)).tz_convert(PHOENIX).month == 2
