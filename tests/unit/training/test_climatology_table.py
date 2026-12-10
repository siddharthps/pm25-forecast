"""The frozen climatology table for the live baseline (#278, T25a; D-097).

Built once from the 2009-2024 rows by `baselines.climatology` itself, so the live baseline and
CV's can't define climatology twice. Its values carry their own sha256, so a hand edit is found.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from airwatch.observations.sites import TRAINING_SITES
from airwatch.training import climatology_table as ct
from airwatch.training.baselines import CALENDAR_PLACES, WINDOW_DAYS, climatology
from airwatch.training.split import TestYearError

A, B = "040130019", "040131003"


def dense(sites: tuple[str, ...] = (A, B), years: tuple[int, ...] = (2023, 2024)) -> pd.DataFrame:
    """A label on every day of `years` for each site, each value distinct."""
    rows = []
    for k, site in enumerate(sites):
        day = date(years[0], 1, 1)
        while day.year <= years[-1]:
            rows.append((site, day, float(day.toordinal() % 97) + 100.0 * k))
            day += timedelta(days=1)
    return pd.DataFrame(rows, columns=["site_id", "target_day", "label"])


def cv_value(train: pd.DataFrame, site: str, day: date) -> float:
    valid = pd.DataFrame({"site_id": [site], "target_day": [day]})
    return float(climatology(train, valid).iloc[0])


def test_every_place_is_cvs_own_climatology() -> None:
    train = dense()
    values = ct.build(train, (A, B))
    assert sorted(values) == [A, B]
    for site in (A, B):
        assert len(values[site]) == CALENDAR_PLACES
        for place, day in enumerate(date(2024, 1, 1) + timedelta(days=i) for i in range(366)):
            assert values[site][place] == cv_value(train, site, day), (site, place)


@pytest.mark.parametrize(
    "day",
    [
        date(2025, 1, 1),
        date(2025, 2, 28),
        date(2025, 3, 1),
        date(2028, 2, 29),
        date(2026, 12, 31),
        date(2026, 7, 4),
    ],
)
def test_the_lookup_is_cvs_climatology_on_that_day(day: date) -> None:
    train = dense()
    values = ct.build(train, (A, B))
    assert ct.lookup(values, A, day) == cv_value(train, A, day)


@given(st.dates(min_value=date(2025, 1, 1), max_value=date(2035, 12, 31)))
def test_any_days_lookup_is_cvs_climatology(day: date) -> None:
    train = dense(sites=(A,), years=(2024,))
    assert ct.lookup(ct.build(train, (A,)), A, day) == cv_value(train, A, day)


def test_a_monitor_off_the_table_has_no_value() -> None:
    assert ct.lookup(ct.build(dense(), (A,)), B, date(2026, 1, 1)) is None


def test_rows_without_a_label_never_count() -> None:
    train = dense(sites=(A,), years=(2024,))
    blank = train.assign(label=np.nan).assign(target_day=train["target_day"] - timedelta(days=366))
    with_blanks = pd.concat([train, blank], ignore_index=True)
    assert ct.build(with_blanks, (A,)) == ct.build(train, (A,))


def test_only_the_listed_monitors_are_kept() -> None:
    assert sorted(ct.build(dense(), (B,))) == [B]


@pytest.mark.parametrize("day", [date(2025, 1, 1), date(2008, 12, 31)])
def test_a_row_outside_2009_to_2024_is_refused(day: date) -> None:
    extra = pd.DataFrame({"site_id": [A], "target_day": [day], "label": [5.0]})
    with pytest.raises(TestYearError, match="outside_dev_period: 1 target day"):
        ct.build(pd.concat([dense(), extra], ignore_index=True), (A, B))


def test_a_listed_monitor_with_a_blank_place_is_refused() -> None:
    """Only January labels: most of the year has none within 15 days."""
    train = dense(sites=(A,), years=(2024,))
    january = train[pd.to_datetime(train["target_day"]).dt.month == 1]
    blank = r"blank_places: 1 monitor\(s\), 3\d\d place"
    with pytest.raises(ct.ClimatologyTableError, match=blank):
        ct.build(january, (A,))


def test_the_refusal_counts_every_monitor_with_a_blank() -> None:
    train = dense(years=(2024,))
    january = train[pd.to_datetime(train["target_day"]).dt.month == 1]
    blank = r"blank_places: 2 monitor\(s\), 6\d\d place"
    with pytest.raises(ct.ClimatologyTableError, match=blank):
        ct.build(january, (A, B))


def test_a_listed_monitor_with_no_rows_is_refused() -> None:
    with pytest.raises(ct.ClimatologyTableError, match=r"blank_places: 1 monitor\(s\), 366 place"):
        ct.build(dense(sites=(A,)), (A, B))


def test_the_record_names_its_rule_source_and_sha() -> None:
    values = ct.build(dense(), (A, B))
    record = ct.record_for(values, source_sha="ab" * 32)
    assert record["decision"] == "D-097"
    assert record["source"] == {"dev-2009-2024.parquet": "ab" * 32}
    assert record["years"] == [2009, 2024]
    assert record["window_days"] == WINDOW_DAYS
    assert record["calendar_places"] == CALENDAR_PLACES
    assert record["sha256"] == ct.values_sha(values)
    assert record["values"] == values


def test_the_record_names_the_command_development_md_runs() -> None:
    record = ct.record_for(ct.build(dense(), (A,)), source_sha="ab" * 32)
    assert record["made_by"] == "python -m airwatch.training.climatology_table"
    development = (Path(__file__).resolve().parents[3] / "DEVELOPMENT.md").read_text("utf-8")
    assert f"uv run {record['made_by']}   #" in development


def test_the_values_sha_ignores_the_monitors_order() -> None:
    values = ct.build(dense(), (A, B))
    assert ct.values_sha(values) == ct.values_sha({B: values[B], A: values[A]})


def test_saving_the_committed_record_gives_the_committed_bytes(tmp_path: Path) -> None:
    """One format, so a rebuild with the same values can't show as a change."""
    committed = ct.TABLE_FILE.read_bytes()
    record = json.loads(committed)
    shuffled = dict(reversed(list(record.items())))
    ct.save(tmp_path / "table.json", shuffled)
    assert (tmp_path / "table.json").read_bytes() == committed


def test_saved_values_read_back_exactly(tmp_path: Path) -> None:
    values = ct.build(dense(), (A, B))
    path = tmp_path / "table.json"
    ct.save(path, ct.record_for(values, source_sha="ab" * 32))
    assert ct.load(path) == values


def test_a_saved_table_is_never_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "table.json"
    path.write_bytes(b"{}")
    with pytest.raises(ct.ClimatologyTableError, match="already_frozen"):
        ct.save(path, ct.record_for(ct.build(dense(), (A,)), source_sha="ab" * 32))
    assert path.read_bytes() == b"{}"


def test_an_edited_value_is_refused(tmp_path: Path) -> None:
    values = ct.build(dense(), (A, B))
    record = ct.record_for(values, source_sha="ab" * 32)
    record["values"][A][10] += 0.5
    path = tmp_path / "table.json"
    ct.save(path, record)
    with pytest.raises(ct.ClimatologyTableError, match="sha256_mismatch"):
        ct.load(path)


def test_a_short_row_is_refused_even_with_a_matching_sha(tmp_path: Path) -> None:
    values = ct.build(dense(), (A,))
    values[A] = values[A][:-1]
    path = tmp_path / "table.json"
    ct.save(path, ct.record_for(values, source_sha="ab" * 32))
    with pytest.raises(ct.ClimatologyTableError, match="wrong_length: 1 monitor"):
        ct.load(path)


def test_the_committed_table_is_whole_and_unedited() -> None:
    values = ct.load()
    assert sorted(values) == sorted(TRAINING_SITES)
    for site, row in values.items():
        assert len(row) == CALENDAR_PLACES, site
        assert all(np.isfinite(row)), site
