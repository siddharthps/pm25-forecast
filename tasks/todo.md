# Task index: AirWatch v2

The tracker is **GitHub Issues** on
[siddharthps/pm25-forecast](https://github.com/siddharthps/pm25-forecast/issues). Each issue holds
its task's "Done when" boxes. This file only maps task numbers (used in the plan and in "Depends
on" lines) to issues. Plan and order: [plan.md](plan.md). Created 2026-11-18 from the approved
drafts.

Milestones: **A: Foundation** (due 2026-11-20) · **B: Skeleton live** (2026-11-25) · **C: Cut
line** (2026-12-16) · **D: Complete**.

| Task | Issue | Title | Milestone | State (from GitHub; checked 2026-12-16) |
| --- | --- | --- | --- | --- |
| T0a | [#1](https://github.com/siddharthps/pm25-forecast/issues/1) | AirNow API account + read the gated docs | A | closed |
| T0b | [#2](https://github.com/siddharthps/pm25-forecast/issues/2) | Prefect Cloud Hobby account + workspace | A | closed |
| T0c | [#3](https://github.com/siddharthps/pm25-forecast/issues/3) | AWS hygiene and project identity | A | closed 2026-11-25 (old key, user and policy deleted); register completed (#96) |
| T0d | [#4](https://github.com/siddharthps/pm25-forecast/issues/4) | Create the new public GitHub repo | A | closed |
| T1 | [#5](https://github.com/siddharthps/pm25-forecast/issues/5) | Day-zero scaffold and quality gates | A | closed |
| T2 | [#6](https://github.com/siddharthps/pm25-forecast/issues/6) | CI on GitHub Actions | A | closed 2026-11-23 (merged #39) |
| T3 | [#7](https://github.com/siddharthps/pm25-forecast/issues/7) | Typed config and time rules | A | closed |
| T3b | [#8](https://github.com/siddharthps/pm25-forecast/issues/8) | Terraform base: data buckets and permissions | A | closed |
| T4 | [#9](https://github.com/siddharthps/pm25-forecast/issues/9) | City data check (D-006) | B | closed |
| T5 | [#10](https://github.com/siddharthps/pm25-forecast/issues/10) | Observations skeleton | B | closed |
| T13 | [#11](https://github.com/siddharthps/pm25-forecast/issues/11) | AQS bulk history download | B | closed |
| T12a | [#12](https://github.com/siddharthps/pm25-forecast/issues/12) | Validation module, first three problem classes | B | closed |
| T6 | [#13](https://github.com/siddharthps/pm25-forecast/issues/13) | Persistence forecast and at-most-once durable record | B | closed |
| T7 | [#14](https://github.com/siddharthps/pm25-forecast/issues/14) | Public JSON and static page | B | closed (live 2026-11-20, D-039) |
| T8 | [#15](https://github.com/siddharthps/pm25-forecast/issues/15) | Prefect daily deployment | B | closed (first scheduled run 2026-11-21, D-040) |
| T9 | [#16](https://github.com/siddharthps/pm25-forecast/issues/16) | Watchdog (EventBridge → Lambda → Prefect / SNS) | B | closed (applied and drilled 2026-11-20, D-041) |
| T10 | [#17](https://github.com/siddharthps/pm25-forecast/issues/17) | Daily scoring | B | closed (merged #74, 2026-11-21, D-042) |
| T11 | [#18](https://github.com/siddharthps/pm25-forecast/issues/18) | Docs stub, number check and README skeleton | B | closed (merged #84, 2026-11-22 UTC, D-043) |
| T14 | [#19](https://github.com/siddharthps/pm25-forecast/issues/19) | Weather ingestion | C | closed 2026-11-25 (#125, #127, #128; D-051, D-052, D-053) |
| T12b | [#20](https://github.com/siddharthps/pm25-forecast/issues/20) | Validation, remaining problem classes and weather sources | C | closed (#129, D-054, 2026-11-24) |
| T15 | [#21](https://github.com/siddharthps/pm25-forecast/issues/21) | Leakage-safe features | C | closed 2026-12-01 (#147, #153; D-062) |
| T16 | [#22](https://github.com/siddharthps/pm25-forecast/issues/22) | CV harness and baselines | C | closed (merged #157, 2026-12-02 UTC, D-065) |
| T17 | [#23](https://github.com/siddharthps/pm25-forecast/issues/23) | MLflow backend and promotion pointer | C | closed (merged #159, 2026-12-02 UTC, D-066 to D-068) |
| T18 | [#24](https://github.com/siddharthps/pm25-forecast/issues/24) | Ridge + Random Forest (CV only) | C | closed (merged #169, 2026-12-03 UTC, D-072, D-073) |
| T19 | [#25](https://github.com/siddharthps/pm25-forecast/issues/25) | XGBoost + LightGBM (CV only) | C | closed (merged #179, 2026-12-03 UTC, D-074) |
| T20 | [#26](https://github.com/siddharthps/pm25-forecast/issues/26) | LSTM (CV only) | C | closed (merged #182, 2026-12-04 UTC, D-075) |
| T21 | [#27](https://github.com/siddharthps/pm25-forecast/issues/27) | TCN (CV only), first on the cut line | C | closed (merged #185, 2026-12-04 UTC, D-076) |
| T22 | [#28](https://github.com/siddharthps/pm25-forecast/issues/28) | Skew measurements | C | closed 2026-12-05 (#189, #197; D-077) |
| T23 | [#29](https://github.com/siddharthps/pm25-forecast/issues/29) | Select the headline and promote it (selection by D-010/D-081 merged #205, 2026-12-06: the TCN; final fit merged #213; promoted 2026-12-08 15:31 UTC, `tcn_final.bin`, run `e3270f9e…`; the first live forecast, for 2026-12-10, made by 12-09's run `aspiring-robin`; closed 2026-12-09) | C | closed |
| T24 | [#30](https://github.com/siddharthps/pm25-forecast/issues/30) | Weekly drift and flags (split into #232 to #236, D-086 to D-089; the first scheduled run 2026-12-14) | C | closed 2026-12-14 |
| T25 | [#31](https://github.com/siddharthps/pm25-forecast/issues/31) | Page map and track-record charts (cut line 2): the map merged #294 (D-101), its basemap #297 (D-102), the charts #299 (D-103) | C | closed 2026-12-12 |
| T26 | [#32](https://github.com/siddharthps/pm25-forecast/issues/32) | AQS re-scoring (cut line 3): cut by the owner's choice (D-104, merged #304), as AQS posts a quarter at a time | C | closed 2026-12-12, not planned |
| T27 | [#33](https://github.com/siddharthps/pm25-forecast/issues/33) | Final test, read once | D | open |
| T28 | [#34](https://github.com/siddharthps/pm25-forecast/issues/34) | Write-up | D | open |
| T29 | [#35](https://github.com/siddharthps/pm25-forecast/issues/35) | Live acceptance | D | open |
| T30 | [#36](https://github.com/siddharthps/pm25-forecast/issues/36) | Retire v1 | D | open: v1 buckets deleted early, 2026-11-25 (D-061) |

## Added along the way (no T-number; plan.md rule 6)

| Issue | Title | Found in | Milestone |
| --- | --- | --- | --- |
| [#42](https://github.com/siddharthps/pm25-forecast/issues/42) | Mutation testing (mutmut) on the existing core logic (merged #95, 2026-11-22 UTC, D-048) | T3b | B |
| [#43](https://github.com/siddharthps/pm25-forecast/issues/43) | uv-lock job: idempotency and step-failure tests (merged #94; closed 2026-11-23) | T3b | B |
| [#52](https://github.com/siddharthps/pm25-forecast/issues/52) | Log timestamps in UTC with the zone shown (one logging setup) (merged #92, 2026-11-22 UTC) | T12a | B |
| [#55](https://github.com/siddharthps/pm25-forecast/issues/55) | Comment audit: delete, file or record every code comment; ratchet ban (merged #60, D-037, D-038, 2026-11-20; row added 2026-12-16) | the owner's request, 2026-11-20 | B |
| [#56](https://github.com/siddharthps/pm25-forecast/issues/56) | Forecast failure log prints the exception message, not only its type (merged #91, 2026-11-22 UTC) | comment audit (#55) | B |
| [#57](https://github.com/siddharthps/pm25-forecast/issues/57) | AirNow POC: replace the 0 sentinel or record it (merged #93, 2026-11-22 UTC, D-047) | comment audit (#55) | B |
| [#58](https://github.com/siddharthps/pm25-forecast/issues/58) | test_publish: pytest ids instead of a dummy 'assert why' (merged #89, 2026-11-22 UTC) | comment audit (#55) | B |
| [#59](https://github.com/siddharthps/pm25-forecast/issues/59) | Leakage property test: assume() instead of an early return (merged #90, 2026-11-22 UTC) | comment audit (#55) | B |
| [#75](https://github.com/siddharthps/pm25-forecast/issues/75) | Watchdog schedules send the time placeholder escaped (fixed in #76; closed 2026-11-22 after a silent morning) | the first real watchdog checks (T9) | B |
| [#78](https://github.com/siddharthps/pm25-forecast/issues/78) | Save CAMS's D+1 forecast each morning, as issued (with T14; running before T23; D-053, merged #128 2026-11-24; closed 2026-11-25 after the first real file was checked) | the write-up plan (T11, D-044) | C |
| [#79](https://github.com/siddharthps/pm25-forecast/issues/79) | The pipeline writes results.json and the chart data (Part A, the CV, skew and validation values: merged #197, D-080, 2026-12-05; the variants on CAMS's rows: #199; T27's key: merged #265, D-091, 2026-12-09; charts 2 to 4's data: merged #267, D-092, 2026-12-09; moved to D at the cut line, 2026-12-16: its open boxes are T27's and T29's output) | T11 (D-043, D-044) | D |
| [#80](https://github.com/siddharthps/pm25-forecast/issues/80) | Draw the write-up's four charts at build time (merged #274, D-094, D-095, 2026-12-10 UTC) | the write-up plan (T11, D-044) | C |
| [#81](https://github.com/siddharthps/pm25-forecast/issues/81) | Block-bootstrap intervals and verdicts (D-045; the module merged #191, D-078, 2026-12-05; T27 and T29 call it; T27's key guards 2025: merged #265, D-091, 2026-12-09; timed: 10,000 resamples of a year in 0.07 s; moved to D at the cut line, 2026-12-16: its open box is T29's) | the write-up plan (T11, D-045) | D |
| [#82](https://github.com/siddharthps/pm25-forecast/issues/82) | Publish the write-up at /report/, kept switched off until T28 (merged #276, D-096, 2026-12-10 UTC; the switch `REPORT_LIVE` stays off until the owner's go after T28) | the write-up plan (T11, D-044) | C |
| [#83](https://github.com/siddharthps/pm25-forecast/issues/83) | Core test suite back under its 30 s budget (merged #85, 2026-11-22 UTC, D-046) | T11 timing checks | B |
| [#86](https://github.com/siddharthps/pm25-forecast/issues/86) | Scheduled run: report a failed step's error by type, as #56 did for the CLI (merged #132, D-055, 2026-11-24) | #56 | C |
| [#87](https://github.com/siddharthps/pm25-forecast/issues/87) | Leakage property: why the unfinished-day test discards 1,220 of 3,220 examples (merged #131, 2026-11-24) | #59 | C |
| [#88](https://github.com/siddharthps/pm25-forecast/issues/88) | One process-zone test helper for the time-zone tests (after #52 and #42 merge; done with the 2026-11-22 audit, group 5; merged #110, 2026-11-23 UTC) | #42 | C |
| [#98](https://github.com/siddharthps/pm25-forecast/issues/98) | Test suite: fix a CI flake and strengthen five weak assertions (audit group 1; merged #104, 2026-11-23 UTC) | the 2026-11-22 test-suite audit | C |
| [#99](https://github.com/siddharthps/pm25-forecast/issues/99) | Test suite: cover the untested error paths and boundaries (audit group 2; merged #105, 2026-11-23 UTC) | the 2026-11-22 test-suite audit | C |
| [#100](https://github.com/siddharthps/pm25-forecast/issues/100) | Test suite: remove or merge 14 redundant cases (audit group 3; merged #106, 2026-11-23 UTC) | the 2026-11-22 test-suite audit | C |
| [#101](https://github.com/siddharthps/pm25-forecast/issues/101) | Remove the unreachable last line of _retryable (metadata.py) (merged #107, 2026-11-23 UTC) | #99 (the 2026-11-22 test-suite audit) | C |
| [#102](https://github.com/siddharthps/pm25-forecast/issues/102) | Test suite: parametrize four sets of look-alike tests (audit group 4; merged #108, 2026-11-23 UTC) | the 2026-11-22 test-suite audit | C |
| [#103](https://github.com/siddharthps/pm25-forecast/issues/103) | Test suite: one home for repeated test setup code (audit group 5; merged #109, 2026-11-23 UTC) | the 2026-11-22 test-suite audit | C |
| [#112](https://github.com/siddharthps/pm25-forecast/issues/112) | Mutation-test the modules that hold the must-never rules (a full run 22 to 36 min; D-059; merged #141 and #142, 2026-11-25 UTC) | the 2026-11-22 test-suite audit | C |
| [#140](https://github.com/siddharthps/pm25-forecast/issues/140) | Rule on #112's last mutmut survivors (merged #142, 2026-11-25 UTC) | #112's full run, 2026-11-24 | C |
| [#143](https://github.com/siddharthps/pm25-forecast/issues/143) | mutmut verdicts flake: a Hypothesis deadline under load counted as a kill (D-060; merged #144, 2026-11-25) | #140's two runs, 2026-11-25 UTC | C |
| [#146](https://github.com/siddharthps/pm25-forecast/issues/146) | Issue-time edge: a row stamped exactly at the issue time is not yet known (live run and CAMS save) | T15 (#21), D-062 | C |
| [#113](https://github.com/siddharthps/pm25-forecast/issues/113) | Watchdog starts the weekly uv-lock run; drop the GitHub cron (merged #136, D-058; applied and drilled 2026-11-24; closed 2026-12-01 after #119's CI passed) | the 2026-11-23 dropped lock run | C |
| [#115](https://github.com/siddharthps/pm25-forecast/issues/115) | Lock PR: open it with a GitHub App token so its own CI counts (merged #116, 2026-11-23 UTC) | #43 (#114's blocked merge, 2026-11-23) | B |
| [#120](https://github.com/siddharthps/pm25-forecast/issues/120) | D-014 timeline review, Checkpoint B (merged #121, 2026-11-24 UTC, D-050) | Checkpoint B's last box | B |
| [#122](https://github.com/siddharthps/pm25-forecast/issues/122) | Lock job: a 7-day cooldown on new Python releases, as for Actions (fill-in, D-050; merged #133, D-056, 2026-11-24) | #119 (a 2-minute-old release, 2026-11-23) | C |
| [#124](https://github.com/siddharthps/pm25-forecast/issues/124) | Core suite back under its 30 s goal after T14's weather tests (fill-in, D-050; merged #135, D-057, 2026-11-24) | T14 (#19), 2026-11-24 | C |
| [#150](https://github.com/siddharthps/pm25-forecast/issues/150) | Weekly lock PR fails CI: `uv lock --check` rejects the job's 7-day wait (merged #151, D-063, 2026-12-01; closed after #119's CI passed) | the 2026-11-30 health check (#119's CI) | C |
| [#154](https://github.com/siddharthps/pm25-forecast/issues/154) | Core suite back under its 30 s goal after T15's tests (fill-in, D-050; quiet median 33.0 s on 2026-12-01; merged #168, D-071, 2026-12-02 UTC) | #21's quiet suite timing, 2026-12-01 | C |
| [#158](https://github.com/siddharthps/pm25-forecast/issues/158) | Pipeline role: read-only on `models/` after T17 (least privilege, D-024; owner applies; merged #162 and applied, 2026-12-02 UTC; checked by the 12-03 scheduled run) | T17 (#23), 2026-12-01 | C |
| [#160](https://github.com/siddharthps/pm25-forecast/issues/160) | Test groups never apply: pytest 9 + xdist 3.8.0 `loadgroup` (fill-in, D-050; merged #166, D-069, 2026-12-02 UTC; the fix released in xdist 3.9.0, 2026-12-11; lockable from 2026-12-18 UTC under D-056's 7-day wait; moved to D at the cut line, 2026-12-16) | T17 (#23), PR #159's CI time budget, 2026-12-01 | D |
| [#163](https://github.com/siddharthps/pm25-forecast/issues/163) | CI's 75 s suite limit fails at random: one commit takes 44–93 s on CI (D-046; before T18, owner's choice; merged #167, D-070, 2026-12-02 UTC) | PR #159 and #162's CI runs, 2026-12-01/02 | C |
| [#164](https://github.com/siddharthps/pm25-forecast/issues/164) | `semver` 3.1.2 ReDoS (GHSA-3qgw-g8j9-rcg4) through Prefect: lock 3.1.3 by the 7-day path (owner's choice; the path took 3.2.0, #176) | Dependabot alerts #1 and #2, 2026-12-02 | C |
| [#171](https://github.com/siddharthps/pm25-forecast/issues/171) | Mutation-test T18's `selection.py` and `run_models.py` (D-073's tie rule, the CV runner; merged #172, 2026-12-03 UTC) | T18 (#24), 2026-12-02 | C |
| [#174](https://github.com/siddharthps/pm25-forecast/issues/174) | Watchdog zip: identical from any folder (merged #175 and applied, 2026-12-03 UTC; the 12-03 watchdog runs passed) | #158's plan, the 2026-12-02 afternoon entry | C |
| [#178](https://github.com/siddharthps/pm25-forecast/issues/178) | Core suite back under D-071's 35 s goal (fill-in, D-050; `main` 46.5 s on 2026-12-03; merged #181, 2026-12-03 UTC: quiet median 34.7 s) | T19's quiet suite timing, 2026-12-03 | C |
| [#184](https://github.com/siddharthps/pm25-forecast/issues/184) | Core suite drifts above 35 s on the same code through the day (fill-in, D-050; `main` 41.2 s at 22:30 on 2026-12-03; merged #192 and #193, D-079: goal 43 s, 2026-12-05) | T21's quiet suite timing, 2026-12-03 | C |
| [#187](https://github.com/siddharthps/pm25-forecast/issues/187) | SPEC's target commands and file tree lag what landed (run_models, sequence.py; fill-in, D-050; merged #203, 2026-12-06, with a test that a named module exists) | the records check before PR #186, 2026-12-04 UTC | C |
| [#195](https://github.com/siddharthps/pm25-forecast/issues/195) | lstm_guard misses torch loaded in a fixture's setup (fill-in, D-050; merged #202, 2026-12-06) | #184's MLflow fix, 2026-12-05 | C |
| [#196](https://github.com/siddharthps/pm25-forecast/issues/196) | The model variants aren't scored on CAMS's CV rows (D-065; merged #199, 2026-12-06: six reruns, the CAMS panel holds the variants) | #79's planning, 2026-12-05 | C |
| [#201](https://github.com/siddharthps/pm25-forecast/issues/201) | Save each variant's per-row CV forecasts, so a row subset is a re-score (fill-in, D-050; code merged #263, 2026-12-10 UTC; the files from the six's rerun, 2026-12-10, results.json merged #270, closed 2026-12-10 UTC) | #196's reruns, 2026-12-06 | C |
| [#206](https://github.com/siddharthps/pm25-forecast/issues/206) | The LSTM guard's teardown check fails mutmut's clean run (#195 follow-up; merged #210, 2026-12-06) | #29's mutmut run, 2026-12-06 | C |
| [#207](https://github.com/siddharthps/pm25-forecast/issues/207) | The headline's final fit by D-082, as a promotable file (split 2026-12-06: #211, #212; merged #213, 2026-12-06: `data/models/tcn_final.bin`) | #29 (T23), 2026-12-06 | C |
| [#208](https://github.com/siddharthps/pm25-forecast/issues/208) | Readable model names on the page and chart (the headline shows `tcn`; merged #219, 2026-12-07: `evaluation/names.py`, the `model_name` macro) | #29 (T23), 2026-12-06 | C |
| [#211](https://github.com/siddharthps/pm25-forecast/issues/211) | Keep each day's feature rows, with a 28-day backfill (D-083; kept beside the records; merged #214, 2026-12-07 UTC; first daily-kept day 2026-12-08, backfill applied 2026-12-07) | #207's scoping, 2026-12-06 | C |
| [#212](https://github.com/siddharthps/pm25-forecast/issues/212) | Forecast with the promoted model in the daily run (the TCN on Prefect Managed; torch timed 2026-12-07: about +42 s a run, it fits D-011; D-084; merged #223, 2026-12-07; #224 merged and the TCN promoted 2026-12-08 UTC; the first `--publish` with it was 12-09's run; closed 2026-12-10 UTC on the owner's OK) | #207's scoping, 2026-12-06 | C |
| [#216](https://github.com/siddharthps/pm25-forecast/issues/216) | Backfill dry run reports 0 days already kept (fill-in, D-050; merged #218, 2026-12-07) | #211's backfill check, 2026-12-07 | C |
| [#221](https://github.com/siddharthps/pm25-forecast/issues/221) | Kill `run.py`'s older mutmut survivors (`TooEarlyError`'s message, the reuse log line, `ingest_drops`' key, `tz`; fill-in, D-050; merged #228, 2026-12-08 UTC) | #212's mutmut run, 2026-12-07 | C |
| [#222](https://github.com/siddharthps/pm25-forecast/issues/222) | The core suite is over D-079's 43 s goal on `main` (about 51 s, quiet PC; D-085: `loadfile`, a 50 s goal, the branch 49.6 s on 2026-12-08; merged #230, 2026-12-08 UTC) | #212's timing check, 2026-12-07 | C |
| [#224](https://github.com/siddharthps/pm25-forecast/issues/224) | The page names the forecaster that issued the day (from `latest.json`, not fixed text); merged #226, 2026-12-08 UTC; closed 2026-12-08 UTC, its last box an ordering rule already met (the promotion is #29's and #212's) | #212's check of files to update, 2026-12-07 | C |
| [#232](https://github.com/siddharthps/pm25-forecast/issues/232) | T24a: Evidently with a pandas 3.1 stub, and the calibrated drift thresholds (D-086; merged #237, 2026-12-08 UTC) | #30's scoping (T24, split on the owner's choice), 2026-12-08 | C |
| [#233](https://github.com/siddharthps/pm25-forecast/issues/233) | T24b: Persistence scored beside the model, the retrain rule, the scoring-failure note (D-087; merged #241, 2026-12-08 UTC) | #30's scoping (T24, split on the owner's choice), 2026-12-08 | C |
| [#234](https://github.com/siddharthps/pm25-forecast/issues/234) | T24c: The weekly drift deployment and its report (D-088; merged #243, deployed and closed 2026-12-09 UTC) | #30's scoping (T24, split on the owner's choice), 2026-12-08 | C |
| [#235](https://github.com/siddharthps/pm25-forecast/issues/235) | T24d: The watchdog relays flags (email and GitHub issue) (merged #245, 2026-12-09 UTC, D-089; applied 17:23 UTC) | #30's scoping (T24, split on the owner's choice), 2026-12-08 | C |
| [#236](https://github.com/siddharthps/pm25-forecast/issues/236) | T24e: The drill end to end, the first report, the page's verdict (code merged #250, 2026-12-09; the owner's first report made 2026-12-09, the drill relayed 2026-12-10 as #269, box 4 ticked; Monday's first scheduled report checked 2026-12-14; closed 2026-12-14) | #30's scoping (T24, split on the owner's choice), 2026-12-08 | C |
| [#239](https://github.com/siddharthps/pm25-forecast/issues/239) | Evidently's dry-month corrcoef warning, and a NaN distance that never flags (fill-in, D-050; merged #253, closed 2026-12-09) | #232's calibration rerun, 2026-12-08 | C |
| [#240](https://github.com/siddharthps/pm25-forecast/issues/240) | Test the daily job's real-edge builders offline (fill-in, D-050; merged #260, closed 2026-12-10 UTC) | #233's mutmut run, 2026-12-08 | C |
| [#246](https://github.com/siddharthps/pm25-forecast/issues/246) | CI's core suite has little headroom under its 135 s limit on slow runners (fill-in, D-050; merged #251, D-090: 213 s, 2026-12-09) | #245's CI runs, 2026-12-09 | C |
| [#248](https://github.com/siddharthps/pm25-forecast/issues/248) | mutmut on GitHub: a module-list input, a fitting time limit, runs that queue (fill-in, D-050; D-048; merged #256, 2026-12-09 UTC; closed 2026-12-10 UTC) | #235's WSL reruns, 2026-12-09 | C |
| [#249](https://github.com/siddharthps/pm25-forecast/issues/249) | biome.json: replace the deprecated linter.rules.recommended before Biome's next major (fill-in, D-050; merged #261, closed 2026-12-10 UTC) | #236's hook runs, 2026-12-09 | C |
| [#255](https://github.com/siddharthps/pm25-forecast/issues/255) | The watchdog's tests catch a dropped time zone only off UTC (`_scheduled_time`, `_find_issue`) (fill-in, D-050; merged #258, closed 2026-12-10 UTC) | #248's known-number run, 2026-12-09 | C |
| [#262](https://github.com/siddharthps/pm25-forecast/issues/262) | The CV leakage property test fails sometimes under the full suite with coverage (its deadline: FlakyFailure around DeadlineExceeded) (fill-in, D-050; D-093, merged #272, closed 2026-12-10 UTC) | #201's full-suite runs, 2026-12-09 | C |
| [#278](https://github.com/siddharthps/pm25-forecast/issues/278) | T25a: The frozen 2009–2024 climatology table for the live baseline (D-097; merged #281, closed 2026-12-10 UTC) | #31's scoping (T25, split on the owner's choices), 2026-12-10 | C |
| [#279](https://github.com/siddharthps/pm25-forecast/issues/279) | T25b: track.json (the live record against the three baselines) and latest.json version 3 (D-097; merged #282, closed 2026-12-10 UTC) | #31's scoping (T25, split on the owner's choices), 2026-12-10 | C |
| [#280](https://github.com/siddharthps/pm25-forecast/issues/280) | T25c: A browser check of the page at 360 px, with an accessibility scan, in CI (D-098; merged #286, 2026-12-11 UTC; 'Browser tests' required by the owner, closed 2026-12-11 UTC) | #31's scoping (T25, split on the owner's choices), 2026-12-10 | C |
| [#284](https://github.com/siddharthps/pm25-forecast/issues/284) | T25d: Keyboard access to the page's scrolling tables (WCAG 2.1.1; merged #285, closed 2026-12-11 UTC) | #280's browser check, 2026-12-10 | C |
| [#287](https://github.com/siddharthps/pm25-forecast/issues/287) | T25e: Keep the category badges whole in the monitor table at desktop width (D-099; merged #289, closed 2026-12-11 UTC) | #280's CI run, 2026-12-10 | C |
| [#291](https://github.com/siddharthps/pm25-forecast/issues/291) | track.json fails AccessDenied on first publish: the pipeline can't list the public bucket (D-100; merged #292, applied 2026-12-11; track.json live from the 2026-12-12 run, closed 2026-12-12) | The 2026-12-11 daily run | C |
| [#296](https://github.com/siddharthps/pm25-forecast/issues/296) | T25f: A faint Census basemap behind the page's map: freeways, city names, 5 km of ground (D-102; merged #297, closed 2026-12-11 UTC) | The owner's look at the live map, 2026-12-11 | C |
| [#301](https://github.com/siddharthps/pm25-forecast/issues/301) | The page's credits call Open-Meteo's weather 'being added'; it is already a model input, and ERA5's C3S origin is credited (D-051's Status) | The 2026-12-12 records (journal Next 4) | C |
| [#305](https://github.com/siddharthps/pm25-forecast/issues/305) | Durango Complex reports live in AirNow but has no 2026 AQS rows; its 2025 AQS data ends 2025-12-22 (cause: a temporary site ID, `04-013-2601`; 8 days skipped; the `aqs_quarter_missing` check; D-106; merged #313, closed 2026-12-14) | #32's AQS lag check (D-104) | C |
| [#306](https://github.com/siddharthps/pm25-forecast/issues/306) | The D-050 check-in: keep the cut line or move it later, once (kept 2026-12-16, D-105; merged #307, closed 2026-12-12) | The plan's check-in (D-050) | C |
| [#314](https://github.com/siddharthps/pm25-forecast/issues/314) | `_reference_rules`: five item-text mutmut survivors from #129, and one equivalent (fill-in, D-050; three exact-text tests, mutant 61 equivalent; merged #319, closed 2026-12-15 UTC) | #305's mutmut run, 2026-12-14 | C |
| [#316](https://github.com/siddharthps/pm25-forecast/issues/316) | Reconcile the whole-list mutmut run's 542 survivors with their recorded explanations (`cams.py` first) (fill-in, D-050; merged #346, #348, #351, #353; closed 2026-12-15) | The owner's mutmut audit, 2026-12-14 | C |
| [#317](https://github.com/siddharthps/pm25-forecast/issues/317) | Mutation-test the modules that shape public output but aren't in `only_mutate` (`aqi`, `docs_macros`, `sites`) (fill-in, D-050; D-107: nine modules join, every module placed; PR #323: `aqi`, `observations/aqs`, `docs_check`, `docs_macros` triaged, 40 killed and 22 explained of 62; PR #326: `openmeteo`, `metadata`, `validation/report` and the zone gap, 142 killed and 24 explained of 166) | The owner's mutmut audit, 2026-12-14 | C |
| [#321](https://github.com/siddharthps/pm25-forecast/issues/321) | aqi: WCAG 2.2's luminance cut (0.04045 for 0.03928), no change to any colour (accessibility, fill-in; low priority; merged #334, closed 2026-12-15 UTC) | #317's `aqi` triage, 2026-12-14 | C |
| [#322](https://github.com/siddharthps/pm25-forecast/issues/322) | Guard against reads without an encoding: `PYTHONWARNDEFAULTENCODING` in CI and mutmut (fill-in; D-108; PR #330) | #317's `docs_check` triage, 2026-12-14 | C |
| [#325](https://github.com/siddharthps/pm25-forecast/issues/325) | `fetch_response` with `attempts < 1` makes no request and hits its "unreachable" line (bug; low priority; PR #328) | #317's `metadata` triage, 2026-12-15 | C |
| [#332](https://github.com/siddharthps/pm25-forecast/issues/332) | Set `PYTHONWARNDEFAULTENCODING` automatically inside the project: a PowerShell profile hook (fill-in; D-109) | The owner's ask after #322, 2026-12-15 | C |
| [#335](https://github.com/siddharthps/pm25-forecast/issues/335) | Test the safety rules inside `main()` and the real-service builders (dry-run defaults, exit codes, private/public buckets) (fill-in, D-050; D-110; merged #337 and #340, closed 2026-12-15) | #316's scope, explained to the owner, 2026-12-15 | C |
| [#338](https://github.com/siddharthps/pm25-forecast/issues/338) | mutmut's WSL fallback stops at its stats pass: loky's cgroup read raises `EncodingWarning` (fill-in; D-108; merged #343; reported upstream as joblib/loky#694; closed 2026-12-15) | #335 part 1's WSL run, 2026-12-15 | C |
| [#342](https://github.com/siddharthps/pm25-forecast/issues/342) | WSL suite after a mutmut run: three disk-walking tests fail on mutmut's `mutants/` folder (fill-in, D-050; D-048's Status, D-029; merged #355, closed 2026-12-15) | #338's WSL baseline, 2026-12-15 | C |
| [#350](https://github.com/siddharthps/pm25-forecast/issues/350) | Whole-list mutmut run on main after #316: every survivor matched by name to a record (fill-in, D-050; D-048, D-110; merged #357, #358, #359, #360, #361; closed 2026-12-16) | #316 part 3, the owner's question, 2026-12-15 | C |
| [#363](https://github.com/siddharthps/pm25-forecast/issues/363) | Record when mutmut is worth running: per change yes, a second whole-list sort no (fill-in, D-050; D-111, refines D-048) | #350's close, the owner's question, 2026-12-16 | C |
| [#366](https://github.com/siddharthps/pm25-forecast/issues/366) | The live snapshot: results.json's live keys and chart 3's data (D-044; serves #79 and T29's #35; built and tested before the window ends; D-114: as of 12-23, run once after the 12-25 run scores that day; merged #370, closed 2026-12-17 UTC) | T29's remaining work, listed at the owner's question, 2026-12-16 | D |
| [#369](https://github.com/siddharthps/pm25-forecast/issues/369) | T27's retry gate accepts any newer D-entry, not one written for the retry (D-112; before the test read) | #366's D-114, the owner's go, 2026-12-16 | D |
| [#376](https://github.com/siddharthps/pm25-forecast/issues/376) | results.json design keys the write-up needs but can't print (serves #34; D-043, D-118) | T28's drafts, 2026-12-16 | D |
| [#383](https://github.com/siddharthps/pm25-forecast/issues/383) | Merge the held weekly lock PR after the test read: D-067's filter, the orjson alerts (D-113; PR #382) | The Dependabot alerts, 2026-12-22 | D |

The **State** column is a snapshot. GitHub is the source of truth, and this column is not kept in
sync.
