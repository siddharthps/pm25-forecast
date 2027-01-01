# Write-up outline (D-022, D-044)

Eight short pages plus the README (D-116). Every page backs up a claim on the bottom line.
Sections whose results are frozen are drafted before the research freeze (2026-12-23), in
verdict-neutral words; the test result, the drill and the live record stay skeletons until
their results exist (D-117). Each page covers every decision in its "Built on" column in
words, naming no ID, and `tests/unit/test_docs_outline.py` checks it by a phrase (D-118).
The style sheet is [STYLE.md](STYLE.md).

## Readers (D-044)

- **The bottom line and the README:** anyone, a hiring manager or a member of the public. Plain
  words, no unexplained terms.
- **The chapters:** a technical reader (an ML or data interviewer). Each term is defined at its
  first use.

## Pages

| Page | File | Answers | Numbers and charts (`results/`) | Built on | Written in |
| --- | --- | --- | --- | --- | --- |
| Bottom line | `docs/index.md` | How good is the forecast, and how far to trust it? | `headline.*`, `test_vs.*`, `live.*`, `skew.*` | all below | T11 skeleton, T28 |
| The forecast | `docs/forecast.md` | What is predicted, and how is it scored? | `design.*` | D-005, D-008, D-009, D-010, D-019, D-045 | T11 skeleton, T28 |
| The data | `docs/data.md` | Where the data comes from, and what the checks found | validation counts; `design.monitors`; `cams_check.*` (CAMS as issued against stitched, on 2026 days, D-119); `skew.airnow_vs_aqs_mae_gap`, stated as AirNow a day or more after the hour, not the live first version (D-077); the weather forecast used live and in test, and its lead-time rule; how CAMS's history is stitched and its daily save; "known at the issue time" (published strictly before it); the daily record's edge cases (a thin D−1); the test year's site-days without a label (Durango's temporary ID, South Phoenix's outage) | D-004, D-006, D-030 to D-034, D-051 to D-054, D-064, D-077, D-106, D-112 | T12b, T28 |
| Models and evaluation | `docs/models.md` | Which variants, what they see, how each was tuned, how the headline was chosen, the test result | CV MAE per variant; `test_vs.*`; **charts 1, 2, 4**; the features (`design.features`); each grid's size (`design.grid_settings.*`); CV's exam rows and climatology inside CV; each family's tuning; the tie rule by paired SE and its same-rank case, with the TCN's result kept without an override; the bootstrap's blocks | D-007 to D-010, D-045, D-062, D-065, D-072 to D-076, D-078, D-081, D-112 | #80 skeleton, T16 to T23, T27, T28 |
| The live record | `docs/live.md` | How the daily forecasts have scored, by forecaster | `live.*`; **chart 3** | D-042, D-044 | #80 skeleton, T28, after T29 |
| How it runs | `docs/how-it-runs.md` | How the daily job stays up and acts once, and how a trained model becomes the one it forecasts with | job, watchdog, drill, tests, cost; the daily feature rows, kept once; the weekly drift verdict (shown after go-live; the full report private) and its flags; the training logbook (MLflow on the owner's PC, backed up to S3), the final fit's model file, and the pointer (`models/production.json`) that only `promote --apply` changes; the retrain rule (the model's rolling MAE against persistence's, `design.retrain_*`) and how the watchdog relays a flag once; the public page, its AQI rules and credits, and the two buckets; the infrastructure in Terraform and the keyless AWS access; how it's tested (property tests on the must-never rules, mutation testing) | D-011 to D-013, D-018, D-019, D-024, D-025, D-028, D-036, D-040 to D-042, D-048, D-059, D-066, D-082 to D-084, D-086 to D-089, D-100, D-110, D-111 | T28 |
| Limits and next steps | `docs/limits.md` | What would change the answer; what v2 doesn't do | `skew.*`; `cams_check.mae_gap`; the backfilled days' stand-in inputs (D-083); the live scores' AQS re-score, not evaluated (D-104); the test's CAMS bar, stronger than CAMS was live (stitched history, D-052); the test year's unscored site-days, by their dates, no count (D-106, D-119); what a team running it would add (owner's ask, 2026-12-16): a second person reviewing each change (here automated checks stand in), a staging copy of the pipeline, on-call with an agreed service target and postmortems, a new model shadowing the live one before it takes over (here `promote --apply` switches at once), service guarantees from the data providers and a monitoring dashboard, more than one person who knows the system, cost and security sign-off; and testing effort in proportion to risk, strictest on the must-never rules | SPEC § Out of scope, D-052, D-083, D-104, D-106 | T28 |
| v1 | `docs/v1.md` | What the first version got wrong, and how this one avoids it | none: design only | D-002, D-008, D-010, D-019, D-116 | T28 |

A page is added to `docs/` (and the nav) in the task that writes its skeleton. The docs check
runs on every page from its first commit.

## Charts (D-044, declared before any result)

Each chart is drawn at build time from a data file the pipeline writes into `results/`, never
saved by hand, so a chart can't disagree with the numbers around it. How they are drawn, shown
and kept pending until their results exist: D-094 (the commands are in DEVELOPMENT.md).

1. **Models against the baselines:** each variant's CV MAE beside persistence, climatology and
   CAMS, plus the headline model's 2025 test MAE.
2. **Error by month:** the headline model against persistence, month by month over 2025.
3. **Live forecast against what happened:** each day up to the snapshot, the headline model's
   days and the launch period marked apart.
4. **Bad-air days:** recall on days rated "Unhealthy for Sensitive Groups" or worse (D-009).

## The live record (D-044)

- Quoted **as of one fixed date:** the end of T29's 14-day window. The page links to the live
  page for today's numbers.
- **Split by forecaster:** the headline model is scored only on the days it issued (each record's
  `method`). The persistence launch period is shown apart.
- **Against all three baselines:** CAMS's D+1 forecast is saved each morning as issued, so the
  live comparison is fair.
- **Against AirNow only:** live scores are preliminary. The AQS re-score is cut (D-104) and
  named on the limits page as "not evaluated" (D-014).
- **The page's live charts** read `track.json`: the same city means as chart 3, and each
  forecaster on common monitor-days with a full 7-day rolling MAE (D-097), over the latest
  60 days, the issued line on model days only (D-103).

## Publishing (D-044)

Served at `siddharthps.github.io/pm25-forecast/report/` by the existing Pages deploy. The deploy
is built and dry-run early but stays switched off until T28's write-up is in, and goes on only
at the owner's go. The switch, `REPORT_LIVE` in `pages.yml`, and the builder: D-096.

## The README

The project's front page, in depth (D-122): the result in plain words first, then for a technical
reader why the scores can be trusted, how a day runs, the data, the models, the operations, the
tests, the limits, the tools, a quickstart and a map of the repo. Its figures are written from
`results/` by `airwatch.devtools.readme`. It names no earlier version: v1 has one page,
`docs/v1.md`, with no link to its code (D-002, D-116). Detail stays on the pages it links to.
