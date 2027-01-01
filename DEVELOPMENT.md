# Development

The one home for the project's commands. `CLAUDE.md` imports this file, so agent sessions and
people read the same copy.

Run every command from the project folder (`cd ~/code/pm25-forecast`). Scripts that change
anything outside this PC are dry runs unless given `--apply`. Keys live in the gitignored `.env`
(names in [.env.example](.env.example); register in [notes/TOKENS.md](notes/TOKENS.md)).

## Checks

Every test run needs `PYTHONWARNDEFAULTENCODING=1` (PEP 597): a text file opened without an
encoding then fails the tests, on Linux too, where UTF-8 is the default and the mistake
would pass (#322, D-108). Python reads it only at start, so a run without it stops at once
and names it. The commands below set it for one command (Bash, WSL); in PowerShell, set it
for the session first: `$env:PYTHONWARNDEFAULTENCODING = "1"`.

To skip typing it in PowerShell 7, put these lines in your profile (`$PROFILE`; D-109): before
each prompt they turn the flag on inside the project folder and off outside it. A one-line
`cd` into the project followed by a test run misses it until the next prompt, and a project
script run there prints botocore's two-line `EncodingWarning`, which is harmless.

```powershell
# pm25-forecast (D-108, D-109): PYTHONWARNDEFAULTENCODING=1 while the current folder is inside
# the project, off again outside it. Checked at every prompt, i.e. after each command.
$global:Pm25Root = Join-Path $HOME 'code\pm25-forecast'
$global:Pm25SetFlag = $false
$global:Pm25PreviousPrompt = $function:prompt

function global:prompt {
    $here = $ExecutionContext.SessionState.Path.CurrentFileSystemLocation.ProviderPath
    $inside = $here -ieq $global:Pm25Root -or
        $here.StartsWith("$global:Pm25Root\", [StringComparison]::OrdinalIgnoreCase)
    if ($inside -and -not $env:PYTHONWARNDEFAULTENCODING) {
        $env:PYTHONWARNDEFAULTENCODING = '1'
        $global:Pm25SetFlag = $true
    } elseif (-not $inside -and $global:Pm25SetFlag) {
        Remove-Item Env:PYTHONWARNDEFAULTENCODING -ErrorAction SilentlyContinue
        $global:Pm25SetFlag = $false
    }
    & $global:Pm25PreviousPrompt
}
```

```bash
uv sync --frozen                       # install exactly what uv.lock says
uv run ruff check . && uv run ruff format --check .
uv run mypy                            # strict; config in pyproject.toml
PYTHONWARNDEFAULTENCODING=1 uv run pytest                          # fast offline core suite, a worker per logical CPU, by file (D-071, D-085; goal: median of 3 quiet runs under 50 s, D-057, D-085; -n 0 = serial); -m slow / -m live are opt-in
SUITE_BUDGET_S=213 PYTHONWARNDEFAULTENCODING=1 uv run pytest       # as CI does: fails if the run takes over 213 s (D-046, D-090)
PYTHONWARNDEFAULTENCODING=1 uv run pytest -m mlflow -n 0          # the tests that build a real MLflow store or import MLflow (#184), about 10 s; their own CI job, a required check (D-068)
PYTHONWARNDEFAULTENCODING=1 uv run pytest -m lstm -n 0            # the LSTM's and the TCN's tests (torch, worker processes), about 35 s; their own CI job, a required check (D-075, D-076)
PYTHONWARNDEFAULTENCODING=1 uv run pytest -m evidently -n 0       # the drift report's tests (Evidently, about 5 s to import), about 15 s; their own CI job (D-086)
uv run playwright install --only-shell chromium   # once per PC (and after a Playwright upgrade in uv.lock): the headless Chromium the browser check uses
PYTHONWARNDEFAULTENCODING=1 uv run pytest -m browser -n 0          # the page in headless Chromium at 360, 320 and 1280 px (D-098), about 18 s: no sideways scroll on a phone, no table wider than its box at 1280 px (D-099), each map dot's number naming its table row and no two dots touching (D-101), the track charts' days, lines, band, labels and CAMS credit (D-103), axe-core's WCAG AA rules, no console error or outside request; screenshots and axe reports in data/reports/browser/; its own CI job, a required check
PYTHONWARNDEFAULTENCODING=1 uv run pytest tests/property --hypothesis-profile=explore   # fresh random search (default is derandomized)
uv run pre-commit run --all-files      # every hook: gitleaks, markdownlint, Vale, Biome, docs check, terraform fmt
node --test tests/site/                # the page's JavaScript tests (Node from .nvmrc)
terraform -chdir=infra test            # infra safety rules on the plan, mock AWS provider, offline
```

## The write-up (docs)

```bash
uv run python -m airwatch.evaluation.draw    # draw the four charts from results/ into docs/charts/ (gitignored), before every build (D-094); refuses a missing, malformed or stale data file
uv run python -m airwatch.evaluation.charts --pending  # write charts 2 to 4's pending files where none exists yet (D-094); never overwrites a result
uv run --group docs zensical build --strict  # build docs/ into site_build/; fails on undefined macros, broken links or anchors
uv run --group docs zensical serve     # preview at http://localhost:8000 while editing
uv run python -m airwatch.devtools.docs_check  # typed numbers, unresolved macros, page length (D-022)
uv run python -m airwatch.devtools.readme      # the README's result tables, rewritten from results/ (D-122); --check only compares; a core test fails on a stale table or a typed number
uv run pre-commit run vale --all-files # the style sheet's banned words (notes/STYLE.md)
```

## The page map's basemap (#296, D-102)

```bash
uv run python -m airwatch.devtools.basemap          # fetch the three pinned Census files into data/basemap/raw/ (once), write site/basemap.json; refuses a file whose sha256 differs from its pin
uv run python -m airwatch.devtools.basemap --check  # rebuild from the same files and compare with the committed file, writing nothing
```

## The Pages artifact (the page, and the report at `/report/`; D-096)

The Pages workflow and CI build it with one builder. A dry run here writes outside the
project (the disk-walking lint tests skip only `site_build/`), and is never uploaded:
nothing here deploys, and `REPORT_LIVE` in `pages.yml` is the owner's alone to turn on.

```bash
uv run --group docs python -m airwatch.devtools.pages_artifact build --out <outside>/page_only --report false        # the page alone, as deployed while the report is off
uv run --group docs python -m airwatch.devtools.pages_artifact build --out <outside>/_site/pm25-forecast --report true  # plus the report: draws, builds strictly, copies into report/
uv run python -m airwatch.devtools.pages_artifact compare <outside>/page_only <outside>/_site/pm25-forecast --added-under report  # only files added under report/ pass
uv run python -m airwatch.devtools.pages_artifact manifest <dir>  # each file's sha256 and path, for a byte-for-byte record
```

CI's docs job runs those three steps on every PR, then lychee (offline, links and anchors,
D-016) over `_site`, laid out like the host so the report's `/pm25-forecast/…` links resolve.

## Mutation testing (Linux only: GitHub by default, WSL as the fallback; D-048)

mutmut needs `fork`, so it runs on Linux. By default it runs on GitHub (`mutmut.yml`, on UTC),
which keeps this PC free: name the modules a change touched. Runs wait in line, one at a time,
first in first out (#248). The paths it may mutate are in `pyproject.toml`'s `[tool.mutmut]`: add
a module by extending `only_mutate`. Every module in `src/` is either there or in
`[tool.airwatch.not_mutated]` with its reason, and a test fails on one in neither (D-107).
A run picks its modules' mutants by name pattern
(`src/airwatch/monitoring/drift.py` is `airwatch.monitoring.drift.*`) and never rewrites
`pyproject.toml`; `airwatch.devtools.mutmut_select` turns the paths into patterns and refuses
one not in the list.

```bash
gh workflow run mutmut.yml --ref <branch> -f modules="src/airwatch/a.py src/airwatch/b.py"  # empty modules: the whole list; the summary names the modules, the minutes and their survivors
```

The fallback is WSL, from a clone in the Linux home folder (the Windows `.venv` can't be shared,
and `/mnt/c` is slow). WSL's uv must meet the pyproject floor; if it doesn't, prefix each `uv`
with `uvx --from uv==<floor>`.

```bash
export MUTMUT_MODULES="src/airwatch/a.py src/airwatch/b.py"  # in WSL, the modules a change touched
export PYTHONWARNDEFAULTENCODING=1
uv sync --frozen && uv run python -m airwatch.devtools.mutmut_select patterns > /tmp/patterns.txt && mapfile -t patterns < /tmp/patterns.txt && uv run mutmut run "${patterns[@]}"  # a refused path stops it here; no patterns: the whole list
uv run mutmut results | uv run python -m airwatch.devtools.mutmut_select filter  # the chosen modules' mutants not killed; `uv run mutmut show <name>` for one
```

mutmut runs pytest, so it needs `PYTHONWARNDEFAULTENCODING=1` too (D-108); `mutmut.yml` sets
it. Each survivor is killed by a new test or explained in the journal. Run it after changing a
mutated module, before its merge. The whole list was sorted once by name (#316, #350): no
second whole-list run and full sort before go-live, and no test that pins a message's wording
only to kill a mutant (D-111).

Timed in WSL (12 CPUs, 2026-11-24): `validation/checks.py` alone takes about 14 min (1,111 mutants),
`watchdog/handler.py` about 5 min, the whole list of 15 modules 22 to 36 min; on 2026-12-02, T18's
`training/models.py` and `training/tuning.py` together about 5 min (222 mutants), and
`training/selection.py` with `training/run_models.py` about 7 min (379, #171; `main()` is untested
by design, `no tests` for its 98). On 2026-12-03, T20's four (`models`, `tuning`, `sequence`,
`run_models`; 1,042 mutants) about 29 min: the LSTM's property test dominates. On 2026-12-04 UTC,
T21's same four (1,150 mutants, the TCN added) about 32 min. On 2026-12-05 UTC, T22's five (`features/history.py`,
`observations/airnow.py`, `observations/airnow_bulk.py`, `training/skew.py`,
`training/airnow_gap.py`; 1,630 mutants) 16 to 19 min. On 2026-12-06 UTC, #196's three
(`evaluation/results.py`, `training/cv.py`, `training/run_models.py`; 1,120 mutants) 8 min.
On 2026-12-07 UTC, #207's four (`tuning.py`, `sequence.py`, `split.py`, `final_fit.py`; 1,182
mutants) 18 min, alongside a final-fit run. On 2026-12-07 UTC, #211's three (`features/daily.py`,
`features/backfill.py`, `forecast/job.py`; 669 mutants) 12 min. On 2026-12-07 UTC, #216's one
(`features/backfill.py`; 219 mutants, 84 of them `main()`'s `no tests`) about 1.5 min.
On 2026-12-08 UTC, #212's four (`forecast/model.py`, `run.py`, `record.py`, `job.py`; 1,092
mutants, the TCN's train/serve tests included) about 17 to 18 min. On 2026-12-08 UTC, #224's
one (`forecast/publish.py`; 329 mutants) about 7 min. On 2026-12-08 UTC, #221's one
(`forecast/run.py`; 538 mutants, 111 of them `main()`'s `no tests`) about 10.5 min.
On 2026-12-08 UTC, #232's three (`evidently_compat.py`, `drift.py`, `drift_calibrate.py`; 542
mutants) about 8 min; #233's four (`score.py`, `retrain.py`, `flags.py`, `job.py`; 932 mutants, 62
of them `job.py`'s real edges' `no tests`) 15 to 17 min.
On 2026-12-09 UTC, #234's four (`weekly.py`, `drift_reference.py`, `drift_job.py`, `compute.py`;
145 of them `main()`'s and `_real_stores`' `no tests`) about 12.5 min, twice.
On 2026-12-09 UTC, #235's one (`watchdog/handler.py`; 1,644 then 1,653 mutants, 44 of them the
real senders' `no tests`) 22 min, then 19 min once the tests shared one moto inbox per module.
On 2026-12-09 UTC, #236's three (`drift_job.py`, `weekly.py`, `drill.py`; 723 mutants, 131 of
them `main()`'s and `_real_store`'s `no tests`) 12 min, then 11 min.
On 2026-12-09 UTC, on GitHub (#248): the whole list of 50 modules (13,594 mutants, 1,514 of them
`no tests`) 128 min; `timeutil.py` alone about 9 min.
On 2026-12-10 UTC, on GitHub: #255's one (`watchdog/handler.py`; 1,653 mutants, 31 survived)
21 min; #240's one (`forecast/job.py`; the real edges tested, `no tests` 0, 25 survived) 32 min;
and #201's two (`training/cv.py`, `training/run_models.py`; 121 of them `main()`'s `no tests`) 13 min.
On 2026-12-15 UTC, #317's nine new modules (D-107; about 1,826 mutants, 125 of them
`validation/report.py`'s `main()`'s `no tests`) 22 min on GitHub, 15 min in WSL.
On 2026-12-15 UTC, #322's three (`docs_macros.py`, `devtools/docs_check.py`,
`validation/report.py`; 125 of them `main()`'s `no tests`) about 5 min on GitHub, with
`PYTHONWARNDEFAULTENCODING=1` (D-108).
On 2026-12-15 UTC, #335's part 1 six (`run`, `backfill`, `drift_reference`, `drill`,
`drift_job`, `registry`) about 18 min, then 12 min; part 2's four (`report`, `results`,
`final_fit`, `watchdog/handler.py`) 26 min, then 27 min, on GitHub.
On 2026-12-15, #338's one (`aqi.py`; 113 mutants) about 9 min in WSL, most of it the stats
pass, the first WSL run past it since D-108's flag (D-108's #338 note).
On 2026-12-15, #316's one (`weather/cams.py`; 484 mutants, 67 survived on `main`) about 7 min on
GitHub and 7 min in WSL (uv through `uvx`, WSL's own below the floor), then 9 min on the branch.
On 2026-12-15, #316 part 2's one (`training/sequence.py`; 539 mutants, 28 survived on `main`)
about 19 min on GitHub and 14 min in WSL (its own uv, now at the floor), then 17 min on the
branch: the torch tests dominate.
On 2026-12-16 UTC, #316 part 3's four (`observations/airnow.py`, `observations/airnow_bulk.py`,
`training/skew.py`, `training/airnow_gap.py`; 1,301 mutants, 70 survived on `main`, 244 of
them the two `main()`s' `no tests`) about
10 min on GitHub and 9 min in WSL, then 13 min on the branch.
On 2026-12-16 UTC, #316 part 4's two (`training/run_cv.py`, `training/baselines.py`; 483
mutants, 41 survived on `main` in UTC and 40 in Chicago, 70 of them `main()`'s `no tests`)
about 11 min on GitHub and 8 min in WSL, then 8.5 min on the branch.
On 2026-12-16 UTC, #342's one (`config.py`; 21 mutants, 9 survived) 519 s in WSL, almost all
of it the stats pass; it left the `mutants/` folder the scope tests now skip.
On 2026-12-16 UTC, on GitHub (#350, run 49722257081): the whole list of 67 modules (18,405
mutants: 687 survived, 27 timeouts, 1 suspicious, 673 `no tests`, 672 of them in D-110's
wiring) 210 min; then its five PRs' reruns 8.5 to 27 min each.
mutmut's stats pass runs the whole suite in one process, unlike xdist's by-file split: a test
that stands in for a module must set it as the package's attribute too, since
`from airwatch.training import tracking` reads that before `sys.modules` (#335). After
changing tests, run `pytest -n 0` once before a mutmut run.
A fixture shared by several tests (`scope="module"`) credits only the first test using it, so mutmut
runs no other test on its mutants: keep fixtures per test in mutated modules' tests. A module
fixture that runs none of the mutated code is safe: the watchdog tests' moto inbox (#245) left the
same 31 survivors. A mutant that fails a property test can time out while Hypothesis shrinks:
it counts as killed, but a quick unit test for the same rule saves minutes. The test selection
includes `tests/integration`: without it, every mutant only those tests catch is reported as a
survivor. `mutmut results` lists every module's unkilled mutants, those never run as "not
checked": filter it to the modules chosen, as above.

Started from Git Bash on Windows, `wsl.exe` drops the quotes inside a `bash -c "…"` command and
Git Bash rewrites `/mnt/c/…` paths. Put the commands in a script with Linux line endings and run
it as a login shell (WSL's `uv` is only on a login shell's path), with path rewriting off:

```bash
MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu -- bash -l /mnt/c/<path>/script.sh
```

## Data, forecast and AWS

```bash
aws sso login --profile pm25           # AWS access (never use long-lived keys); lasts 8 hours; logging in again inside a session doesn't extend it, so log in just before a long job (notes/TOKENS.md)
PYTHONWARNDEFAULTENCODING=1 uv run pytest -m live -o log_cli=true --log-cli-level=INFO   # opt-in real-API checks, counts only
AWS_PROFILE=pm25 uv run python scripts/aqs_bulk.py           # AQS history to S3: dry run; --apply acts
AWS_PROFILE=pm25 uv run python scripts/weather_bulk.py       # ERA5, GFS archive, CAMS history to S3 (paced): dry run; --apply acts
AWS_PROFILE=pm25 uv run python scripts/airnow_bulk.py        # AirNow history 2019-05-28 to 2024-12-31 to S3 (D-077), about 7 to 8 h: dry run; --time-days 2 times it; --apply acts
AWS_PROFILE=pm25 uv run python -m airwatch.weather.coverage  # every hour and value of that download (reads only; report in data/reports/weather/)
AWS_PROFILE=pm25 uv run python scripts/cams_gap.py            # D-052's CAMS gap, about 1 h (reads only; --days 2 to time it; data/reports/cams_gap/)
AWS_PROFILE=pm25 uv run python -m airwatch.features.history  # the 2009–2024 feature table (D-008, D-062), about 13 min (reads only; data/features/, report in data/reports/features/)
AWS_PROFILE=pm25 uv run python -m airwatch.features.history --weather gfs_archive  # T22's 2024 table on archived GFS forecasts (D-077), about 25 s (reads only; gfs-2024.parquet)
AWS_PROFILE=pm25 uv run python -m airwatch.training.run_cv   # the baselines in CV, 2019–2024 (D-065; reads only; needs the feature table; report in data/reports/cv/)
AWS_PROFILE=pm25 uv run python -m airwatch.training.run_models --model ridge   # one model in nested CV, 2019–2024 (D-072; --model forest 40 min to 1.5 h, 42 min on 2026-12-10), and on CAMS's rows beside CAMS (D-065, #196; reads the CAMS history too); report and every exam row's forecasts (`<model>_forecasts.parquet`, #201) in data/reports/cv/, one MLflow run
AWS_PROFILE=pm25 uv run python -m airwatch.training.run_models --model lstm    # the LSTM, six single-thread fits at a time (D-075), about 41 min; also logs CPU seconds
AWS_PROFILE=pm25 uv run python -m airwatch.training.run_models --model tcn     # the TCN, run as the LSTM (D-076), about 30 min
AWS_PROFILE=pm25 uv run python -m airwatch.training.final_fit --reproduce 2024   # the final fit's known-number check: fold 2024's setting and MAE as in CV (D-082), about 8 min
AWS_PROFILE=pm25 uv run python -m airwatch.training.final_fit   # the headline (results.json) fitted for 2025 by D-082, about 10 min; data/models/<name>_final.bin, one MLflow run
AWS_PROFILE=pm25 uv run python -m airwatch.training.final_fit --reproduce 2024 --save   # the same check, keeping that fit as data/models/<name>_fold2024.bin for T27's proof (D-112); nothing to MLflow
AWS_PROFILE=pm25 uv run python -m airwatch.training.final_test --proof   # T27's scoring proved on 2024 (D-112): CV's fold-2024 numbers from the saved file, the GFS path against gfs-2024.parquet, the bootstrap twice; report in data/reports/test_proof/; reads only, no key
AWS_PROFILE=pm25 uv run python -m airwatch.training.final_test --test-read-2025   # T27: the 2025 test, read ONCE, only at the owner's go on or after 2026-12-23 Chicago (D-008, D-112); writes reports/test-read/2025/ markers and results/
AWS_PROFILE=pm25 uv run python -m airwatch.training.skew      # T22's weather skew, six monthly folds (D-077), about 30 s; reproduces T19's 2024 MAE first; data/reports/skew/weather.*, one MLflow run
uv run python -m airwatch.monitoring.drift_calibrate   # the drift thresholds from 2009–2024 only (D-086), about 9 min on 12 CPUs (8 min 40 s, 2026-12-08) (reads the local feature tables; writes src/airwatch/monitoring/drift_thresholds.json); run once, never re-tuned after a live result
AWS_PROFILE=pm25 uv run python -m airwatch.training.climatology_table   # the live baseline's frozen climatology table, once (D-097), about 25 s; reads only (the local feature table and the AQS labels), writes src/airwatch/training/climatology_table.json and refuses an existing one
uv run python -m airwatch.monitoring.drift_reference --record   # the drift reference's sha256 into drift_reference.json (D-088; reads the local feature table only)
AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_reference   # the frozen reference to models/drift/ in the private bucket: dry run; --apply uploads it once (D-088)
AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_job   # the weekly drift check on the real data, a dry run (--run-day D); needs the reference uploaded; files no minutes
AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_job --html data/reports/drift/<name>.html   # the same, and saves the report it built to that new local file (#236); a short or recorded week builds none
AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drill   # the drill drift flag under reports/flags/drill/ (D-089): dry run; --apply writes it once; the watchdog's next check relays it (notes/guides/T24-EVIDENTLY.md)
uv run python -m airwatch.evaluation.results   # results/results.json and chart 1's data from data/reports/ (D-080; reads only the reports, refuses a missing or stale one); fills the live keys from data/reports/live/snapshot.json when it exists (D-114)
AWS_PROFILE=pm25 uv run python -m airwatch.evaluation.live_snapshot --as-of 2026-12-23   # T29's live snapshot, ONCE, at the owner's go, after the 12-25 run scores 12-23 (D-114): reads the private bucket only (days up to the date), writes data/reports/live/snapshot.json, results/chart_live.json and only the live keys of results.json; refuses a record without a score
AWS_PROFILE=pm25 uv run python -m airwatch.training.airnow_gap  # T22's AirNow-vs-AQS gap (D-077; reads only; refuses an unfinished download); data/reports/skew/airnow.*
uv run mlflow ui --backend-store-uri sqlite:///data/mlflow/mlflow.db   # the training logbook at http://localhost:5000 (D-066)
AWS_PROFILE=pm25 uv run python -m airwatch.training.registry backup    # the logbook to models/mlflow/backup/: dry run; --apply acts (D-066)
AWS_PROFILE=pm25 uv run python -m airwatch.training.registry promote --model-file F --method M --run-id R   # models/production.json: dry run; --apply acts (D-066)
uv run python scripts/city_check.py    # the frozen D-006 city check (reads only; cached in data/)
AWS_PROFILE=pm25 uv run python -m airwatch.validation.report --source all  # D-033/D-054 report (reads only; AQS key from .env)
AWS_PROFILE=pm25 uv run python -m airwatch.forecast.run   # D+1 forecast: dry run; --publish acts
AWS_PROFILE=pm25 uv run python scripts/model_dry_run.py      # #212: the daily run with tcn_final.bin, dry, on the latest due day (--target-day D); reads only, the pointer in memory (D-084)
AWS_PROFILE=pm25 uv run python -m airwatch.features.backfill  # the 28 days of feature rows before the first daily-kept one (D-083): dry run (counts the days already kept and those --apply would keep, #216); --apply keeps them; needs a daily-kept day first
```

## Dependencies: the 7-day wait (D-056, D-063)

Every `uv lock` takes a release only once it is 7 days old: the wait is `pyproject.toml`'s
`[tool.uv] exclude-newer`, so the weekly lock job (`uv-lock-upgrade.yml`, started by the
watchdog on Mondays, D-058), CI's `uv lock --check` and a local `uv lock` all agree. Never pass
`--exclude-newer` on the command line: it writes a setting into `uv.lock` that the others
don't have, and CI's check fails (#150).

- **Adding a package or raising a minimum:** pick a release at least 7 days old
  (`uv add "pkg>=<that version>"`). A newer one fails at once, and uv's error names it.
- **A security fix past the week:** `uv lock --upgrade-package <pkg>` takes the newest release
  past the wait, which may be newer than the advisory's fixed one: check that release's date,
  notes and the advisory's range before the PR (#164 took 3.2.0 for a fix in 3.1.3).
- **An urgent release** (a security fix inside the week):
  1. on a branch, add `exclude-newer-package = { <pkg> = false }` under `[tool.uv]` in
     `pyproject.toml`, so neither this lock nor the next weekly run holds it back;
  2. `uv lock --upgrade-package <pkg>`, then every export below, and a PR;
  3. a week later, remove the exemption and run `uv lock` (the lock's versions stay).

## After a `uv.lock` change, and before a Terraform plan

```bash
uv export --frozen --no-dev --emit-index-url --no-emit-project --no-header --format requirements.txt > requirements/prefect-run.txt  # after any uv.lock change (D-040); torch from the CPU index (D-084)
uv export --frozen --no-dev --group drift --emit-index-url --no-emit-project --no-header --format requirements.txt > requirements/prefect-drift.txt  # likewise: the weekly drift run's, the daily one's plus Evidently (D-088)
uv export --frozen --only-group watchdog --no-emit-project --no-header --format requirements.txt > requirements/watchdog.txt  # likewise (D-041)
uv run python -m airwatch.watchdog.build  # the watchdog Lambda's zip, into infra/build/, before any terraform plan (D-041)
```

Infrastructure lives in `infra/`. The owner runs `plan` and `apply`, following
[infra/README.md](infra/README.md). CI never has AWS credentials.
