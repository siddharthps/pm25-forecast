"""`aqs_quarter_missing` (#305): a site AirNow lists that has no AQS hours in a quarter its
agency has posted for another site -> warn, rows kept.

The case behind it: AQS filed Durango Complex's hours from 2025-12-22 under a temporary site ID,
so its own ID had no 2026 rows while Maricopa's other sites had three quarters. A quarter no
site of the agency has yet is AQS's normal posting lag, not a finding.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from airwatch.observations.schema import POC_NOT_GIVEN
from airwatch.observations.sites import SITE_COORDS
from airwatch.validation.checks import Severity, ValidationResult, Window, run_checks
from airwatch.validation.reference import Monitor, Reference, parse_monitors
from tests.unit.validation.helpers import concat, frame, varying

PHOENIX = ZoneInfo("America/Phoenix")
CBSA = "38060"
MARICOPA = "0643"
OTHER_AGENCY = "9999"
DURANGO = "040139812"
TEMPE = "040134005"
CASA_GRANDE = "040210001"
RULE = "aqs_quarter_missing"
NOW = datetime(2026, 12, 14, 18, tzinfo=UTC)


def local(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, tzinfo=PHOENIX).astimezone(UTC)


def hours_on(site: str, *days: datetime, source: str = "aqs") -> pd.DataFrame:
    """Three hours from each given time, from `source`: enough to count as present."""
    poc = POC_NOT_GIVEN if source == "airnow" else 3
    method = None if source == "airnow" else "182"
    return concat(
        *(
            frame(varying(3), site=site, poc=poc, method=method, source=source, start=d)
            for d in days
        )
    )


def monitor(site: str, agency: str | None) -> Monitor:
    lat, lon = SITE_COORDS[site]
    return Monitor(site, 3, date(2010, 5, 1), None, lat, lon, CBSA, "182", agency)


def reference(agencies: dict[str, str | None], airnow: tuple[str, ...] | None = None) -> Reference:
    listed = tuple(agencies) if airnow is None else airnow
    return Reference(
        monitors=tuple(monitor(s, a) for s, a in agencies.items()),
        airnow_coords={s: (SITE_COORDS[s],) for s in listed},
        city_cbsa=CBSA,
    )


def check(df: pd.DataFrame, ref: Reference | None) -> ValidationResult:
    sites = tuple(
        sorted(set(df["site_id"]) | ({m.site_id for m in ref.monitors} if ref else set()))
    )
    window = Window(local(2025, 1, 1, 0), local(2026, 1, 1, 0))
    return run_checks(
        df,
        window=window,
        tz=PHOENIX,
        sites=sites,
        now=NOW,
        coverage_from="first_reading",
        reference=ref,
    )


Q1, Q2, Q3 = local(2026, 2, 1), local(2026, 5, 1), local(2026, 8, 1)
LATE_2025 = local(2025, 12, 21)


def test_durangos_case_names_each_quarter_its_agency_posted_without_it() -> None:
    df = concat(hours_on(DURANGO, LATE_2025), hours_on(TEMPE, LATE_2025, Q1, Q2, Q3))
    result = check(df, reference({DURANGO: MARICOPA, TEMPE: MARICOPA}))
    f = result.finding(RULE)
    assert (f.problem_class, f.severity, f.count, f.excluded) == (
        "coverage gaps",
        Severity.WARN,
        3,
        0,
    )
    assert f.items == tuple(
        {"site_id": DURANGO, "quarter": q, "agency": MARICOPA}
        for q in ("2026-Q1", "2026-Q2", "2026-Q3")
    )
    assert result.passed
    assert len(result.clean) == len(df)


def test_a_quarter_no_site_of_the_agency_has_is_the_posting_lag() -> None:
    df = concat(hours_on(DURANGO, LATE_2025, Q1), hours_on(TEMPE, LATE_2025, Q1))
    assert check(df, reference({DURANGO: MARICOPA, TEMPE: MARICOPA})).finding(RULE).count == 0


def test_another_agencys_quarter_never_counts() -> None:
    df = concat(hours_on(DURANGO, LATE_2025), hours_on(CASA_GRANDE, LATE_2025, Q1, Q2))
    result = check(df, reference({DURANGO: MARICOPA, CASA_GRANDE: OTHER_AGENCY}))
    assert result.finding(RULE).count == 0


def test_a_site_airnow_does_not_list_is_not_judged() -> None:
    df = concat(hours_on(DURANGO, LATE_2025), hours_on(TEMPE, LATE_2025, Q1))
    ref = reference({DURANGO: MARICOPA, TEMPE: MARICOPA}, airnow=(TEMPE,))
    assert check(df, ref).finding(RULE).count == 0


def test_quarters_before_a_sites_first_hour_are_not_missing() -> None:
    df = concat(hours_on(DURANGO, Q2), hours_on(TEMPE, LATE_2025, Q1, Q2))
    assert check(df, reference({DURANGO: MARICOPA, TEMPE: MARICOPA})).finding(RULE).count == 0


def test_a_gap_between_two_readings_is_found_too() -> None:
    df = concat(hours_on(DURANGO, Q1, Q3), hours_on(TEMPE, Q1, Q2, Q3))
    f = check(df, reference({DURANGO: MARICOPA, TEMPE: MARICOPA})).finding(RULE)
    assert f.items == ({"site_id": DURANGO, "quarter": "2026-Q2", "agency": MARICOPA},)


def test_airnow_hours_are_not_aqs_hours() -> None:
    """AirNow reporting the site is the reason to look, never proof AQS has the quarter."""
    df = concat(
        hours_on(DURANGO, LATE_2025),
        hours_on(DURANGO, Q1, source="airnow"),
        hours_on(TEMPE, LATE_2025, Q1),
        hours_on(TEMPE, Q2, source="airnow"),
    )
    f = check(df, reference({DURANGO: MARICOPA, TEMPE: MARICOPA})).finding(RULE)
    assert f.items == ({"site_id": DURANGO, "quarter": "2026-Q1", "agency": MARICOPA},)


@pytest.mark.parametrize(
    ("peer_hour", "missing"),
    [
        (datetime(2026, 3, 31, 23, tzinfo=PHOENIX), ()),
        (datetime(2026, 4, 1, 0, tzinfo=PHOENIX), ("2026-Q2",)),
    ],
)
def test_quarters_are_local_phoenix_quarters(peer_hour: datetime, missing: tuple[str, ...]) -> None:
    """31 March 23:00 in Phoenix is 1 April 06:00 UTC: still the first quarter."""
    peer = frame([8.0], site=TEMPE, poc=3, method="182", start=peer_hour.astimezone(UTC))
    df = concat(hours_on(DURANGO, Q1), hours_on(TEMPE, Q1), peer)
    f = check(df, reference({DURANGO: MARICOPA, TEMPE: MARICOPA})).finding(RULE)
    assert tuple(i["quarter"] for i in f.items) == missing


def test_a_site_whose_agency_aqs_does_not_give_is_not_judged() -> None:
    df = concat(hours_on(DURANGO, LATE_2025), hours_on(TEMPE, LATE_2025, Q1))
    assert check(df, reference({DURANGO: None, TEMPE: MARICOPA})).finding(RULE).count == 0


def test_two_sites_missing_the_same_quarter_are_both_named_in_site_id_order() -> None:
    west = "040130019"
    df = concat(
        hours_on(TEMPE, LATE_2025),
        hours_on(DURANGO, LATE_2025),
        hours_on(west, LATE_2025, Q1),
    )
    ref = reference({TEMPE: MARICOPA, DURANGO: MARICOPA, west: MARICOPA})
    assert [i["site_id"] for i in check(df, ref).finding(RULE).items] == [TEMPE, DURANGO]


def test_without_a_reference_the_rule_does_not_run() -> None:
    df = concat(hours_on(DURANGO, LATE_2025), hours_on(TEMPE, LATE_2025, Q1))
    with pytest.raises(KeyError):
        check(df, None).finding(RULE)


def test_the_agency_code_parses_from_aqs_monitor_rows() -> None:
    row = {
        "state_code": "04",
        "county_code": "013",
        "site_number": "9812",
        "parameter_code": "88101",
        "poc": 3,
        "open_date": "2010-05-01",
        "close_date": None,
        "latitude": 33.4265,
        "longitude": -112.11821,
        "cbsa_code": "38060",
        "last_method_code": "182",
        "monitoring_agency_code": MARICOPA,
    }
    [with_code] = parse_monitors([row])
    [blank] = parse_monitors([{**row, "monitoring_agency_code": ""}])
    [absent] = parse_monitors([{k: v for k, v in row.items() if k != "monitoring_agency_code"}])
    assert (with_code.agency_code, blank.agency_code, absent.agency_code) == (MARICOPA, None, None)


def test_a_site_with_hours_but_no_monitor_record_is_not_judged() -> None:
    """AQS listing no monitor is `site_outside_city`'s finding; this rule just skips the site."""
    df = concat(hours_on(DURANGO, LATE_2025), hours_on(TEMPE, LATE_2025, Q1))
    ref = reference({TEMPE: MARICOPA}, airnow=(DURANGO, TEMPE))
    assert check(df, ref).finding(RULE).count == 0


def _two_agency_reference() -> Reference:
    lat, lon = SITE_COORDS[DURANGO]
    return Reference(
        monitors=(
            Monitor(DURANGO, 3, date(2010, 5, 1), None, lat, lon, CBSA, "182", MARICOPA),
            Monitor(DURANGO, 5, date(2014, 11, 19), None, lat, lon, CBSA, "182", OTHER_AGENCY),
            monitor(TEMPE, MARICOPA),
            monitor(CASA_GRANDE, OTHER_AGENCY),
        ),
        airnow_coords={s: (SITE_COORDS[s],) for s in (DURANGO, TEMPE, CASA_GRANDE)},
        city_cbsa=CBSA,
    )


@pytest.mark.parametrize(
    ("tempe", "casa_grande", "named"),
    [
        ((Q1,), (Q1,), MARICOPA),
        ((), (Q1,), OTHER_AGENCY),
        ((Q1,), (), MARICOPA),
    ],
)
def test_a_site_with_two_agencies_names_the_lowest_code_that_posted(
    tempe: tuple[datetime, ...], casa_grande: tuple[datetime, ...], named: str
) -> None:
    df = concat(
        hours_on(DURANGO, LATE_2025),
        hours_on(TEMPE, LATE_2025, *tempe),
        hours_on(CASA_GRANDE, LATE_2025, *casa_grande),
    )
    f = check(df, _two_agency_reference()).finding(RULE)
    assert f.items == ({"site_id": DURANGO, "quarter": "2026-Q1", "agency": named},)
