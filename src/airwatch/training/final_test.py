"""T27: the 2025 test, read once (#33; D-008, D-014, D-045, D-106, D-112).

The only module that creates T27's key (`evaluation.guard.TestRead`, D-091). It hands one out
only through the gate:

- **The freeze flag:** the typed `--test-read-2025`, and the date in America/Chicago on or after
  the freeze day, `FREEZE_DAY` (D-014). Both are checked before anything is written.
- **The markers,** write-once in the private bucket under `reports/test-read/2025/`:
  `started.json` before any 2025 row is read, `finished.json` once every output is written.
  Each holds the time, the commit and the retry's D-entry, never a score.
- **Never twice:** with `finished.json` there, the gate stays shut. With `started.json` alone
  (a run that crashed), it opens once more only for `--retry-after-crash D-NNN`, naming a
  D-entry newer than D-112 that `notes/DECISIONS.md` holds, while no output file holds a test
  value; `retry.json` is write-once too, so there is one retry at most.

The run (`read_once`) keeps that order: a preflight that reads no 2025 row (the model file, D-010's
headline in `results.json`, the development labels, clean outputs), so a mistake there costs
nothing; the gate; the year's inputs as issued (`features.issued`); the headline's forecasts and
the scores (`evaluation.year_score`); every output written through a scratch folder and moved
into `results/`; then `finished.json`. It logs counts and paths, never a score (D-008).

The proof (`prove`, D-112) runs the same table, forecast and scoring code on 2024 without the
gate or the key: (a) a model file fitted for fold 2024 (`final_fit --reproduce 2024 --save`) on
the development table matches CV's fold-2024 numbers for the headline, persistence and
climatology, and on CAMS's rows the headline and CAMS; (b) the issued feature path built for 2024
equals T22's `gfs-2024.parquet`; (c) the bootstrap repeats exactly.

    AWS_PROFILE=pm25 uv run python -m airwatch.training.final_test --proof
    AWS_PROFILE=pm25 uv run python -m airwatch.training.final_test --test-read-2025
"""

from __future__ import annotations

import io
import json
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.evaluation import charts, results
from airwatch.evaluation.bootstrap import RESAMPLES
from airwatch.evaluation.guard import TestRead, filled_test_keys
from airwatch.evaluation.year_score import Check, YearScore, against_cv, fill, score_year
from airwatch.features.history import DEV_LAST
from airwatch.features.issued import YearInputs
from airwatch.observations.metadata import TEST_YEAR
from airwatch.timeutil import ISSUE_TZ, ensure_utc, to_local
from airwatch.training.split import outer_fold, require_dev

if TYPE_CHECKING:
    from airwatch.storage import S3Store

__all__ = [
    "FINISHED",
    "FREEZE_DAY",
    "PROOF_YEAR",
    "RETRY",
    "STARTED",
    "Ask",
    "GateError",
    "Proof",
    "ProofResult",
    "Run",
    "close_gate",
    "freeze_open",
    "open_gate",
    "outputs_hold_test_values",
    "prove",
    "read_once",
    "score_known_year",
]

FREEZE_DAY = date(2026, 12, 23)
PROOF_YEAR = DEV_LAST.year
FREEZE_TZ = ISSUE_TZ
THIS_DECISION = 112
MARKERS = f"reports/test-read/{TEST_YEAR}/"
STARTED = f"{MARKERS}started.json"
FINISHED = f"{MARKERS}finished.json"
RETRY = f"{MARKERS}retry.json"
D_ID = re.compile(r"D-(\d{3})")


class GateError(ReportableError):
    """The test read's gate stays shut (D-008, D-112)."""


@dataclass(frozen=True)
class Ask:
    """What the command asked for: the flag, a retry's D-entry, the clock and the commit."""

    flag: bool
    retry: str | None
    now: datetime
    commit: str


def freeze_open(now: datetime) -> bool:
    """Whether the date in America/Chicago at `now` is on or after the freeze day."""
    return to_local(now, FREEZE_TZ).date() >= FREEZE_DAY


def _marker(now: datetime, commit: str, retry: str | None) -> bytes:
    body = {
        "year": TEST_YEAR,
        "at_utc": ensure_utc(now).isoformat(),
        "commit": commit,
        "retry": retry,
    }
    return (json.dumps(body, indent=1) + "\n").encode("utf-8")


def _require_new_decision(retry: str, decisions: str) -> None:
    match = D_ID.fullmatch(retry)
    why = None
    if match is None:
        why = f"{retry} is not a D-entry's id"
    elif int(match.group(1)) <= THIS_DECISION:
        why = f"{retry} is not newer than D-{THIS_DECISION}"
    elif not re.search(rf"^## {retry} ·", decisions, flags=re.MULTILINE):
        why = f"{retry} is not in notes/DECISIONS.md"
    if why is not None:
        raise GateError(f"the retry needs a new D-entry: {why} (D-112)")


def open_gate(
    store: S3Store, ask: Ask, *, decisions: str, outputs_hold_test_values: bool
) -> TestRead:
    """T27's key, once the flag, the clock and the markers allow it; a GateError otherwise."""
    if not ask.flag:
        raise GateError("the test read needs --test-read-2025 (D-112)")
    if not freeze_open(ask.now):
        there = to_local(ask.now, FREEZE_TZ).date()
        raise GateError(
            f"the freeze opens on {FREEZE_DAY} in {FREEZE_TZ.key} (D-014); it is {there} there"
        )
    if store.get(FINISHED) is not None:
        raise GateError(f"the {TEST_YEAR} test was read already: never twice (D-008)")
    started = store.get(STARTED) is not None
    if ask.retry is None:
        if started:
            raise GateError(
                "a test read started and never finished: "
                "a retry needs a new D-entry and --retry-after-crash (D-112)"
            )
        if not store.create_if_absent(STARTED, _marker(ask.now, ask.commit, None)):
            raise GateError("another test read started first (D-112)")
        return TestRead()
    if not started:
        raise GateError("nothing to retry: no test read has started (D-112)")
    _require_new_decision(ask.retry, decisions)
    if outputs_hold_test_values:
        raise GateError(
            "an output file holds a test value: a retry would be a second read (D-008, D-112)"
        )
    if not store.create_if_absent(RETRY, _marker(ask.now, ask.commit, ask.retry)):
        raise GateError("the one retry is used already (D-112)")
    return TestRead()


def close_gate(store: S3Store, now: datetime, commit: str) -> None:
    """Write `finished.json` once every output is written; refuse a second one."""
    if store.get(STARTED) is None:
        raise GateError("no test read has started (D-112)")
    if not store.create_if_absent(FINISHED, _marker(now, commit, None)):
        raise GateError("the finished marker is there already (D-112)")


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _any_value(node: object) -> bool:
    if isinstance(node, dict):
        return any(_any_value(v) for v in node.values())
    if isinstance(node, list):
        return any(_any_value(v) for v in node)
    return node is not None


def outputs_hold_test_values(results_dir: Path) -> bool:
    """Whether any output file in `results_dir` holds a test value, or can't be read to tell."""
    results = _read(results_dir / "results.json")
    months = _read(results_dir / "chart_months.json")
    bad_air = _read(results_dir / "chart_bad_air.json")
    models = _read(results_dir / "chart_models.json")
    if not all(isinstance(x, dict) for x in (results, months, bad_air, models)):
        return True
    month_rows = months.get("months", [])
    bars = bad_air.get("bars", [])
    return bool(
        filled_test_keys(results)
        or _any_value([[m.get("rows"), m.get("mae")] for m in month_rows])
        or bad_air.get("bad_air_days") is not None
        or _any_value([[b.get("called"), b.get("recall")] for b in bars])
        or any(_any_value(p.get("test")) for p in models.get("panels", []))
    )


class Served(Protocol):
    """A model read from its file (`sequence.Served`): its name and its forecasts."""

    model: str

    def forecast(self, inputs: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray: ...


def _refuse(message: str) -> ReportableError:
    return ReportableError(f"final_test: {message}")


def year_table(inputs: YearInputs, year: int) -> pd.DataFrame:
    """`year`'s feature rows with each site-day's label and CAMS mean, blank where none."""
    days = pd.to_datetime(inputs.features["target_day"])
    rows = inputs.features.loc[
        days.dt.year == year, ["site_id", "monitor", "target_day", "pm_mean_d1"]
    ]
    keys = ["site_id", "target_day"]
    table = rows.merge(inputs.labels[[*keys, "label"]], on=keys, how="left")
    table = table.merge(inputs.cams[[*keys, "cams_mean"]], on=keys, how="left")
    return table.reset_index(drop=True)


def _forecast(served: Served, features: pd.DataFrame, table: pd.DataFrame) -> pd.Series:
    from airwatch.training.sequence import inputs_from  # noqa: PLC0415

    values = np.asarray(served.forecast(inputs_from(features), table), dtype=float)
    return pd.Series(values, index=table.index)


def _train(labels: pd.DataFrame, table: pd.DataFrame, year: int) -> pd.DataFrame:
    """The labelled rows climatology may read: the table's monitors, up to the gap day."""
    days = pd.Series(pd.to_datetime(labels["target_day"]).dt.date, index=labels.index)
    keep = labels["site_id"].isin(table["site_id"].unique()) & labels["label"].notna()
    keep &= days <= outer_fold(year).train_last
    return labels.loc[keep, ["site_id", "target_day", "label"]].reset_index(drop=True)


@dataclass(frozen=True)
class Run:
    """The single test read's edges: the bucket, the outputs, and each loader."""

    store: S3Store
    results_dir: Path
    decisions: str
    commit: str
    now: Callable[[], datetime]
    build: Callable[[], results.Built]
    model: Callable[[], Served]
    dev_labels: Callable[[], pd.DataFrame]
    year_inputs: Callable[[TestRead], YearInputs]
    resamples: int = RESAMPLES


def _publish(
    filled: results.Built, chart_files: dict[str, dict[str, Any]], out: Path, key: TestRead
) -> list[str]:
    """Write every output into a scratch folder beside `out`, then move each into `out`."""
    out.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".test-read-", dir=out.parent))
    try:
        results.write(filled, scratch, key=key)
        for name, data in chart_files.items():
            charts.write(name, data, scratch)
        names = sorted(p.name for p in scratch.iterdir())
        for name in names:
            (scratch / name).replace(out / name)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return names


def read_once(run: Run, ask: Ask) -> dict[str, Any]:
    """The single test read, in its order; a summary of counts, never a score."""
    built = run.build()
    headline = str(built.results["headline"]["model"])
    served = run.model()
    if served.model.lower() != headline:
        raise _refuse(f"the model file is {served.model.lower()}, D-010's headline is {headline}")
    dev_labels = run.dev_labels()
    held = outputs_hold_test_values(run.results_dir)
    if held and ask.retry is None:
        raise _refuse("an output file already holds a test value (D-008)")
    key = open_gate(run.store, ask, decisions=run.decisions, outputs_hold_test_values=held)
    inputs = run.year_inputs(key)
    table = year_table(inputs, TEST_YEAR)
    forecast = _forecast(served, inputs.features, table)
    scored = score_year(
        table,
        _train(dev_labels, table, TEST_YEAR),
        headline,
        forecast,
        year=TEST_YEAR,
        resamples=run.resamples,
        key=key,
    )
    filled, chart_files = fill(built, scored, key=key)
    written = _publish(filled, chart_files, run.results_dir, key)
    close_gate(run.store, run.now(), run.commit)
    return {
        "year": TEST_YEAR,
        "headline": headline,
        "site_days": len(table),
        "unlabelled": scored.unlabelled,
        "no_d1": scored.no_d1,
        "exam_rows": len(scored.main),
        "cams_rows": len(scored.on_cams),
        "written": written,
    }


@dataclass(frozen=True)
class Proof:
    """The proof's edges on 2024: CV's reports, the development data, the fold-2024 model file,
    and the GFS table built now beside the one T22 saved."""

    reports: Path
    dev_table: Callable[[], pd.DataFrame]
    dev_labels: Callable[[], pd.DataFrame]
    dev_cams: Callable[[], pd.DataFrame]
    model: Callable[[], Served]
    gfs_built: Callable[[], pd.DataFrame]
    gfs_saved: Callable[[], pd.DataFrame]
    resamples: int = RESAMPLES


@dataclass(frozen=True)
class ProofResult:
    """Part (a)'s line-up with CV, whether (b)'s tables are equal and (c)'s bootstrap repeats."""

    checks: list[Check]
    gfs_same: bool
    repeats: bool

    @property
    def ok(self) -> bool:
        return all(c.same for c in self.checks) and self.gfs_same and self.repeats


def _known_year(proof: Proof) -> tuple[pd.DataFrame, pd.DataFrame, str, pd.Series]:
    dev = proof.dev_table()
    require_dev(dev["target_day"])
    labels = proof.dev_labels()
    inputs = YearInputs(features=dev, labels=labels, cams=proof.dev_cams())
    table = year_table(inputs, PROOF_YEAR)
    served = proof.model()
    forecast = _forecast(served, dev, table)
    return table, _train(labels, table, PROOF_YEAR), served.model.lower(), forecast


def score_known_year(proof: Proof) -> YearScore:
    """Part (a)'s scores: 2024 scored by the test's own code, no gate and no key."""
    table, train, headline, forecast = _known_year(proof)
    return score_year(table, train, headline, forecast, year=PROOF_YEAR, resamples=proof.resamples)


def _round_trip(table: pd.DataFrame) -> pd.DataFrame:
    buffer = io.BytesIO()
    table.to_parquet(buffer, index=False, engine="pyarrow")
    return pd.read_parquet(io.BytesIO(buffer.getvalue()), engine="pyarrow")


def prove(proof: Proof) -> ProofResult:
    """Parts (a), (b) and (c) of D-112's proof on 2024."""
    table, train, headline, forecast = _known_year(proof)
    first = score_year(table, train, headline, forecast, year=PROOF_YEAR, resamples=proof.resamples)
    again = score_year(table, train, headline, forecast, year=PROOF_YEAR, resamples=proof.resamples)
    built, saved = _round_trip(proof.gfs_built()), proof.gfs_saved()
    try:
        pd.testing.assert_frame_equal(built, saved)
    except AssertionError:
        gfs_same = False
    else:
        gfs_same = True
    return ProofResult(
        checks=against_cv(first, proof.reports), gfs_same=gfs_same, repeats=first.vs == again.vs
    )
