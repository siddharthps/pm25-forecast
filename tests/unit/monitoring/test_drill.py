"""The drill flag writer (#236; D-089): one drift flag under `reports/flags/drill/`, once.

- A dry run writes nothing and shows the key and body it would write.
- `--apply` writes exactly one object, create-once, under the drill folder only; a second
  drill for the same week never overwrites the first.
- The file passes the watchdog relay's own field checks, read as a drill that opens an issue.
- Whatever the day, the key is never a real flag's key, so a drill can't use up a real
  flag's markers.
"""

import io
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from airwatch.monitoring import drill, flags, weekly
from airwatch.watchdog import handler as wd
from tests.unit.forecast.fakes import MemoryStore

DAY = date(2026, 12, 9)
AT = datetime(2026, 12, 9, 18, 30, tzinfo=UTC)


class _S3:
    """The one S3 call the relay's reader makes, on a MemoryStore."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803  (boto3's names)
        assert Bucket == "private"
        data = self.store.get(Key)
        assert data is not None
        return {"Body": io.BytesIO(data)}


def test_a_dry_run_writes_nothing_and_shows_what_it_would() -> None:
    store = MemoryStore()
    out = drill.write(store, run_day=DAY, written_at=AT, apply=False)
    assert store.objects == {}
    assert out.key == "reports/flags/drill/drift/week=2026-12-09/flag.json"
    assert out.written is False
    assert json.loads(out.body) == {
        "kind": "drift",
        "run_day": "2026-12-09",
        "columns": ["drill"],
        "count": 1,
        "rule": "D-086",
        "written_at_utc": "2026-12-09T18:30:00+00:00",
    }


def test_apply_writes_exactly_the_one_drill_file() -> None:
    store = MemoryStore()
    out = drill.write(store, run_day=DAY, written_at=AT, apply=True)
    assert out.written is True
    assert out.exists is True
    assert store.objects == {out.key: out.body}


def test_a_second_drill_for_the_same_week_never_overwrites_the_first() -> None:
    store = MemoryStore()
    first = drill.write(store, run_day=DAY, written_at=AT, apply=True)
    again = drill.write(store, run_day=DAY, written_at=AT + timedelta(hours=1), apply=True)
    assert again.written is False
    assert again.exists is True
    assert store.objects == {first.key: first.body}


def test_a_dry_run_after_apply_says_it_is_already_written() -> None:
    store = MemoryStore()
    drill.write(store, run_day=DAY, written_at=AT, apply=True)
    before = dict(store.objects)
    out = drill.write(store, run_day=DAY, written_at=AT, apply=False)
    assert out.exists is True
    assert store.objects == before


def test_the_relay_reads_it_as_a_drill_that_opens_an_issue() -> None:
    store = MemoryStore()
    out = drill.write(store, run_day=DAY, written_at=AT, apply=True)
    flag = wd._read_flag(_S3(store), "private", out.key)
    assert flag.drill is True
    assert flag.opens_issue is True
    assert flag.title == "drift flag: 1 inputs drifted (week of 2026-12-09)"
    assert flag.base == "reports/flag-relay/drill/drift/week=2026-12-09/flag/"


@given(st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 12, 31)))
def test_the_key_is_never_a_real_flags_whatever_the_day(day: date) -> None:
    key = drill.key(day)
    assert key.startswith(f"{flags.PREFIX}drill/")
    assert key != weekly.flag_key(day)
    assert key.removeprefix(f"{flags.PREFIX}drill/") == weekly.flag_key(day).removeprefix(
        flags.PREFIX
    )
