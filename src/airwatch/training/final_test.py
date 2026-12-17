"""T27: the 2025 test, read once (#33; D-008, D-014, D-045, D-106, D-112, D-115).

The only module that creates T27's key (`evaluation.guard.TestRead`, D-091). It hands one out
only through the gate:

- **The freeze flag:** the typed `--test-read-2025`, and the date in America/Chicago on or after
  the freeze day, `FREEZE_DAY` (D-014). Both are checked before anything is written.
- **The markers,** write-once in the private bucket under `reports/test-read/2025/`:
  `started.json` before any 2025 row is read, `finished.json` once every output is written.
  Each holds the time, the commit and the retry's D-entry, never a score.
- **Never twice:** with `finished.json` there, the gate stays shut. With `started.json` alone
  (a run that crashed), it opens once more only for `--retry-after-crash D-NNN`, naming a
  D-entry newer than D-112 that `notes/DECISIONS.md` holds, whose heading names the retry
  (`Retry of the 2025 test read … (#33)`) and is dated on or after the start's date in
  America/Chicago (D-115), while no output file holds a test value; `retry.json` is write-once
  too, so there is one retry at most.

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

import argparse
import dataclasses
import io
import json
import logging
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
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
    "main",
    "open_gate",
    "outputs_hold_test_values",
    "prove",
    "read_once",
    "require_flag_and_clock",
    "score_known_year",
]

log = logging.getLogger(__name__)

FREEZE_DAY = date(2026, 12, 23)
PROOF_YEAR = DEV_LAST.year
FREEZE_TZ = ISSUE_TZ
THIS_DECISION = 112
RETRY_DECISION = 115
RETRY_TITLE = f"Retry of the {TEST_YEAR} test read"
RETRY_HEADING = re.compile(rf"(\d{{4}}-\d{{2}}-\d{{2}}) · {RETRY_TITLE}\b.*\(#33\)")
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


def _start_day(started: bytes) -> date | None:
    """The Chicago date of `started.json`'s `at_utc`; None when it can't be read."""
    try:
        at = datetime.fromisoformat(json.loads(started)["at_utc"])
        return to_local(at, FREEZE_TZ).date()
    except (ValueError, TypeError, KeyError):
        return None


def _why_not_for_the_retry(retry: str, heading: str, started: bytes) -> str | None:
    """D-115: the heading names the retry, and its date is on or after the start's in Chicago."""
    shape = RETRY_HEADING.fullmatch(heading)
    if shape is None:
        return f"{retry}'s heading doesn't name the retry: '{RETRY_TITLE}' … '(#33)'"
    try:
        day = date.fromisoformat(shape.group(1))
    except ValueError:
        return f"{retry}'s heading date {shape.group(1)} is not a real date"
    start = _start_day(started)
    if start is None:
        return "the start marker's time can't be read"
    if day < start:
        return f"{retry} is dated {day}, before the read started on {start} in {FREEZE_TZ.key}"
    return None


def _require_new_decision(retry: str, decisions: str, started: bytes) -> None:
    match = D_ID.fullmatch(retry)
    heading = re.search(rf"^## {re.escape(retry)} · (.*)$", decisions, flags=re.MULTILINE)
    rule = THIS_DECISION
    if match is None:
        why: str | None = f"{retry} is not a D-entry's id"
    elif int(match.group(1)) <= THIS_DECISION:
        why = f"{retry} is not newer than D-{THIS_DECISION}"
    elif heading is None:
        why = f"{retry} is not in notes/DECISIONS.md"
    else:
        why, rule = _why_not_for_the_retry(retry, heading.group(1), started), RETRY_DECISION
    if why is not None:
        raise GateError(f"the retry needs a new D-entry: {why} (D-{rule})")


def require_flag_and_clock(ask: Ask) -> None:
    """The gate's first two checks, which read nothing: the typed flag, then the clock."""
    if not ask.flag:
        raise GateError("the test read needs --test-read-2025 (D-112)")
    if not freeze_open(ask.now):
        there = to_local(ask.now, FREEZE_TZ).date()
        raise GateError(
            f"the freeze opens on {FREEZE_DAY} in {FREEZE_TZ.key} (D-014); it is {there} there"
        )


def open_gate(
    store: S3Store, ask: Ask, *, decisions: str, outputs_hold_test_values: bool
) -> TestRead:
    """T27's key, once the flag, the clock and the markers allow it; a GateError otherwise."""
    require_flag_and_clock(ask)
    if store.get(FINISHED) is not None:
        raise GateError(f"the {TEST_YEAR} test was read already: never twice (D-008)")
    started = store.get(STARTED)
    if ask.retry is None:
        if started is not None:
            raise GateError(
                "a test read started and never finished: "
                "a retry needs a new D-entry and --retry-after-crash (D-112)"
            )
        if not store.create_if_absent(STARTED, _marker(ask.now, ask.commit, None)):
            raise GateError("another test read started first (D-112)")
        return TestRead()
    if started is None:
        raise GateError("nothing to retry: no test read has started (D-112)")
    _require_new_decision(ask.retry, decisions, started)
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

    @property
    def model(self) -> str: ...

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
    days = pd.to_datetime(labels["target_day"]).dt.date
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


PROOF_DIR = Path("data/reports/test_proof")
DECISIONS = Path("notes/DECISIONS.md")


def _git(*args: str) -> str:
    done = subprocess.run(  # noqa: S603  (fixed arguments, no shell)
        ["git", *args],  # noqa: S607  (git from the PATH, as every developer command)
        capture_output=True,
        check=True,
        encoding="utf-8",
    )
    return done.stdout


def _commit() -> str:
    """The commit that runs, refused while a tracked file has uncommitted changes."""
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        raise _refuse(
            "the working tree has uncommitted changes: commit them first, so the marker names "
            "the code that ran"
        )
    return _git("rev-parse", "HEAD").strip()


def _headline() -> str:
    from airwatch.training.final_fit import headline_model  # noqa: PLC0415

    return headline_model()


def proof_report(result: ProofResult) -> dict[str, Any]:
    """The proof's verdicts and part (a)'s numbers beside CV's, 2024 only."""
    return {
        "year": PROOF_YEAR,
        "ok": result.ok,
        "gfs_same": result.gfs_same,
        "repeats": result.repeats,
        "checks": [dataclasses.asdict(c) for c in result.checks],
    }


def render_proof(report: dict[str, Any]) -> str:
    lines = [
        f"# T27's proof on {report['year']} (D-112)",
        "",
        "| Forecaster | Rows | n | CV n | MAE | CV MAE | Verdict |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
        *(
            f"| {c['forecaster']} | {c['rows']} | {c['n']} | {c['cv_n']} | {c['mae']:.6f} "
            f"| {c['cv_mae']:.6f} | {'same' if c['same'] else 'DIFFERENT'} |"
            for c in report["checks"]
        ),
        "",
        f"GFS table built now equals `gfs-{report['year']}.parquet`: {report['gfs_same']}.",
        f"The bootstrap repeats exactly: {report['repeats']}.",
        f"Every part holds: {report['ok']}.",
        "",
    ]
    return "\n".join(lines)


def _proof_edges(store: S3Store, tz: Any) -> Proof:
    from airwatch.features.history import GFS_TABLE_NAME, OUT_DIR, TABLE_NAME, gfs_days  # noqa: PLC0415
    from airwatch.features.issued import issued_features  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.training.final_fit import MODEL_DIR  # noqa: PLC0415
    from airwatch.training.run_cv import load_cams, load_labels  # noqa: PLC0415
    from airwatch.training.sequence import load_model_file  # noqa: PLC0415

    headline = _headline()
    return Proof(
        reports=results.REPORTS,
        dev_table=lambda: pd.read_parquet(OUT_DIR / TABLE_NAME),
        dev_labels=lambda: load_labels(store, tz),
        dev_cams=lambda: load_cams(store, TRAINING_SITES, tz),
        model=lambda: load_model_file(
            (MODEL_DIR / f"{headline}_fold{PROOF_YEAR}.bin").read_bytes()
        ),
        gfs_built=lambda: issued_features(
            store, TRAINING_SITES, tz, gfs_days(), years=range(PROOF_YEAR, PROOF_YEAR + 1)
        ),
        gfs_saved=lambda: pd.read_parquet(OUT_DIR / GFS_TABLE_NAME),
    )


def _read_edges(store: S3Store, tz: Any, commit: str) -> Run:
    from airwatch.features.issued import year_inputs  # noqa: PLC0415
    from airwatch.forecast.pointer import load_model  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.training.run_cv import load_labels  # noqa: PLC0415
    from airwatch.training.sequence import load_model_file  # noqa: PLC0415

    def deployed() -> Served:
        promoted = load_model(store, required=True)
        if promoted is None:
            raise _refuse("no promoted model")
        return load_model_file(promoted[1])

    return Run(
        store=store,
        results_dir=results.RESULTS_DIR,
        decisions=DECISIONS.read_text(encoding="utf-8"),
        commit=commit,
        now=lambda: datetime.now(UTC),
        build=results.build,
        model=deployed,
        dev_labels=lambda: load_labels(store, tz),
        year_inputs=lambda key: year_inputs(store, TRAINING_SITES, tz, TEST_YEAR, key=key),
    )


def main(argv: list[str] | None = None) -> int:
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415

    parser = argparse.ArgumentParser(description="T27: the 2025 test, read once (D-112).")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--proof", action="store_true", help="the same scoring on 2024, no key")
    mode.add_argument("--test-read-2025", dest="read", action="store_true", help="the one read")
    parser.add_argument("--retry-after-crash", metavar="D-NNN", help="the one retry (D-112)")
    args = parser.parse_args(argv)
    if args.retry_after_crash and not args.read:
        parser.error("--retry-after-crash needs --test-read-2025")
    configure()
    try:
        if args.read:
            ask = Ask(
                flag=True, retry=args.retry_after_crash, now=datetime.now(UTC), commit=_commit()
            )
            require_flag_and_clock(ask)
        settings = get_settings()
        session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
        store = S3Store(session.client("s3"), settings.data_bucket)
        if args.read:
            summary = read_once(_read_edges(store, settings.city_tz, ask.commit), ask)
            log.info("the %d test is read: %s", TEST_YEAR, json.dumps(summary))
            return 0
        report = proof_report(prove(_proof_edges(store, settings.city_tz)))
    except ReportableError as exc:
        log.error("final_test stopped: %s", exc)
        return 1
    PROOF_DIR.mkdir(parents=True, exist_ok=True)
    (PROOF_DIR / f"proof-{PROOF_YEAR}.json").write_text(
        json.dumps(report, indent=1) + "\n", encoding="utf-8"
    )
    (PROOF_DIR / f"proof-{PROOF_YEAR}.md").write_text(render_proof(report), encoding="utf-8")
    for line in render_proof(report).splitlines():
        if line.startswith("|") or line.startswith(("GFS", "The", "Every")):
            log.info("%s", line)
    return 0 if report["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
