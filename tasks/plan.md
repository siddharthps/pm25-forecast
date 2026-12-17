# Implementation Plan: AirWatch v2 (V1)

Source spec: [notes/SPEC.md](../notes/SPEC.md) (V1, approved 2026-11-18) · Decisions:
[notes/DECISIONS.md](../notes/DECISIONS.md) · Status: **approved by the owner on 2026-11-18** ·
Dates are America/Chicago.

**Tracker:** GitHub Issues on
[siddharthps/pm25-forecast](https://github.com/siddharthps/pm25-forecast/issues), created
2026-11-18. There are 36 issues (#1–#36) with 4 milestones, and each issue holds its task's "Done
when" boxes. [todo.md](todo.md) maps T-numbers to issue numbers. This file and `notes/` moved into
the repo in T1 (#5). The ticks below follow GitHub; the issues are the source of truth.

## Overview

The build has two parts. First, a **walking skeleton**, live by **2026-11-25** (D-014): every
module exists in a crude form. The persistence baseline forecasts daily, the page is up and the
watchdog is on. Second, a **deepening phase**: each module gets more depth inside a pipeline that
already works, ending at the **research freeze on 2026-12-23**. The cut-line check is on
2026-12-16. The plan front-loads the risky, slow and outside-world pieces, because last time the
delivery path was built last and its bugs surfaced three days before the deadline.

## Architecture decisions (already settled; one home each)

| Topic | Decision |
| --- | --- |
| Repo | New public repo; the old one made private (D-002) |
| Data | AQS history + AirNow live, with the gap measured (D-004); per-monitor next-day mean (D-005) |
| City | Declared data check (D-006): **Phoenix** won (D-030), with its 10 monitors and their instrument types (D-032) |
| Weather | Observed for training, forecasts as issued for test and live (D-007) |
| Evaluation | Develop on 2009–2024 with rolling CV, test on 2025 read once, then live (D-008); MAE + 3 baselines (D-009); 6 frozen variants (D-010); reported-only intervals and verdicts, Frozen (D-045) |
| Runtime | Prefect Cloud Managed + EventBridge→Lambda watchdog, S3 conditional write (D-011, verified in D-034); issue 06:00 Chicago for D+1 (D-019); AWS access keyless or a rotated narrow key (D-024) |
| Infra and repo | Terraform (D-018); `siddharthps/pm25-forecast` (D-017); skills in the repo (D-020) |
| Ways of working | Validation split T12a/T12b (D-021, rules in D-033 and D-054); light write-up rules (D-022); owner drives each new tool first (D-023); tests in parallel (D-035), the suite's speed and CI limit (D-046) |
| Page | GitHub Pages + public JSON in its own bucket (D-012, D-028); AQI per EPA's TAD, schema-checked files, a go-live gate (D-036) |
| Monitoring | Daily scoring, weekly drift, retraining by hand (D-013) |
| Scaffold and docs | uv src layout (D-015); Zensical + a separate link checker (D-016); the docs setup and its checks (D-043); the write-up's plan: pages, charts, live snapshot, `/report/` (D-044) |

## Dependency graph

```text
T0 owner accounts ──────────────┐ (AirNow key, Prefect Cloud, AWS hygiene + Terraform, new repo)
T1 scaffold → T2 CI → T3 config/time → T3b Terraform base (buckets, IAM)
                         │
          T4 city check (first: metadata only)
                         │
          ┌──────────────┴───────────────┐
          T5 observations + site mapping  T13 AQS bulk download (starts as soon as T4+T5 allow: slowest)
                         │
                  T12a validation (3 problem classes)
                         │
                  T6 forecast + durable record
                         │
          ┌──────────────┼──────────────┐
          T7 publish+site  T8 Prefect deploy  T10 daily scoring
                         │
                  T9 watchdog ───────────► T11 docs stub ► CHECKPOINT 11-25
                                                   │
T14 weather → T12b validation (rest) → T15 features → T16 CV harness + baselines → T17 MLflow
        → T18–T22 variants (in declared order) → T23 promote headline
        → T24 drift + flags, T25 map, T26 AQS re-score ► CHECKPOINT 12-16 (cut line)
        → T27's code built and proved ► FREEZE 12-23 → T27 final test (read once) → T28 write-up
        → T29 live criteria (on its own calendar) → T30 retire v1
```

## Task list (index; the full bodies are in [todo.md](todo.md))

### Phase 0: Owner actions (start today, in parallel)

- [x] T0a: AirNow account + read the gated docs (OQ-1) · *owner* (2026-11-18; key storage in
  the repo and live check follow in T1/T5)
- [x] T0b: Prefect Cloud Hobby account + workspace · *owner* (2026-11-18; CLI login check in T8)
- [x] T0c: AWS hygiene: SSO login, $5 alarm, v1 key deactivated, Terraform 1.17.2, state bucket
  · *owner, agent guides* (2026-11-18; old key, user and policy deleted 2026-11-25)
- [x] T0d: Create `siddharthps/pm25-forecast` (D-017) · *owner approves, agent runs* (2026-11-18)

### Phase 1: Foundation (week 1)

- [x] T1: Day-zero scaffold and quality gates (merged #37, 2026-11-18)
- [x] T2: CI on GitHub Actions (SHA-pinned) (merged #39, 2026-11-18; #6 closed 2026-11-23,
  after the lock-job PR passed CI)
- [x] T3: Typed config + time rules, with DST property tests (merged #40, 2026-11-18)
- [x] T3b: Terraform base: versioned private data bucket, public JSON bucket (D-028), pipeline IAM
  · *owner runs the first apply* (merged #41, 2026-11-18)

### Checkpoint A: Foundation (target 2026-11-20)

- [x] `uv sync --frozen`, lint, `mypy --strict` and the core tests pass locally and in CI on a PR
- [x] Secret scan runs in CI; the noreply email is verified on the first commit
- [x] Owner reviews before the skeleton begins (the milestone A notes review, #44/#45)

### Phase 2: Walking skeleton (week 1, target 2026-11-25)

- [x] T4: City data check (D-006), **first**: freeze the thresholds, score the candidates, write
  a D-entry (merged #46, 2026-11-18; Phoenix, D-030)
- [x] T5: Observations skeleton: AirNow live + AQS client, daily means, AirNow↔AQS site mapping,
  matching instrument types (merged #47, 2026-11-18)
- [x] T13: AQS bulk history download, started as soon as T4 and T5 allow (runs in the background)
  (merged #48, 2026-11-18; 1,217,348 rows)
- [x] T12a: Validation module + report, first 3 problem classes, on AirNow and AQS (D-021) (merged
  #51, 2026-11-19)
- [x] T6: Persistence forecast + at-most-once durable record (merged #53, 2026-11-19; first real
  record for 2026-11-20)
- [x] T7: Public JSON + static page on GitHub Pages (merged #54, 2026-11-19; **live 2026-11-20**,
  D-039)
- [x] T8: Prefect daily deployment (Managed pool, 06:00 Chicago) (deployed 2026-11-20, D-040;
  first scheduled run 2026-11-21)
- [x] T9: Watchdog: EventBridge → Lambda → Prefect API / SNS, in Terraform (D-018) (merged #72,
  applied and drilled 2026-11-20, D-041)
- [x] T10: Daily scoring of each forecast day, two mornings later on settled AirNow data (D-042;
  merged #74, 2026-11-21)
- [x] T11: Bottom line + outline + style sheet (Vale), docs stub, `results.json` number check,
  README skeleton (D-022) (merged #84, 2026-11-22 UTC)
- [x] #83: Core test suite back under its 30 s budget (D-046; merged #85, 2026-11-22 UTC)

### Checkpoint B: Skeleton live (2026-11-25), plus the D-014 review

- [x] The page shows a real D+1 persistence forecast produced by the scheduled run, with no manual
  action (2026-11-21: the forecast for 2026-11-22)
- [x] The watchdog dry drill passes (record present → no action; record absent → trigger)
  (2026-11-20, four drill invokes, D-041)
- [x] **Re-evaluate the timeline (D-014)**; any change becomes a new D-entry before results are seen
  (2026-11-23, D-050: dates kept, one check-in on Sat 12-12, waypoints below)

### Phase 3: Deepen (weeks 2–5)

- [x] T14: Weather ingestion: ERA5 history, Previous Runs archive, live forecast, CAMS
- [x] #78: Save CAMS's D+1 forecast each morning, as issued (D-044). **With T14**, which builds
  the CAMS download; running and verified about a week **before T23**, since the live record
  scores the model only on days it issued itself
- [ ] The write-up's build work (D-044, D-045): #79 the pipeline writes `results.json` and the
  chart data; #80 the charts drawn at build; #81 the bootstrap intervals and verdicts (before
  T27); #82 the `/report/` deploy, dry-run and kept off until T28 (merged #276, D-096)
- [x] T12b: Validation: remaining problem classes + weather sources (D-021)
  (2026-11-24, D-054, #129)
- [x] T15: Leakage-safe features + property tests + mutation testing
  (2026-12-01, D-062, #147, #153)
- [x] T16: CV harness + 3 baselines (must reproduce a hand-computed persistence MAE first)
  (2026-12-02 UTC, D-065, #157)
- [x] T17: MLflow backend (OQ-2) + promotion pointer
  (2026-12-02 UTC, D-066, D-067, D-068, #159)
- [x] T18: Ridge + Random Forest (CV only)
  (2026-12-03 UTC, D-072, D-073, #169)
- [x] T19: XGBoost + LightGBM (CV only; time one small run first)
  (2026-12-03 UTC, D-074, #179)
- [x] T20: LSTM (CV only)
  (2026-12-04 UTC, D-075, #182)
- [x] T21: TCN (CV only), **first on the cut line**
  (2026-12-04 UTC, D-076, #185)
- [x] T22: Skew measurements: forecasts-only variant + the AirNow-vs-AQS gap
  (both measured 2026-12-05 UTC, D-077, #189; in `results.json` by #197; closed 2026-12-05)
- [x] T23: Select the headline by the frozen rule, then promote it into the daily forecast
  (the TCN, D-081; promoted 2026-12-08 UTC; closed 2026-12-09, #29)
- [x] T24: Weekly Evidently drift + flags (email + GitHub issue)
  (split 2026-12-08: #232 to #236; #232 merged #237, D-086; #233 merged #241, D-087; #234
  merged #243, D-088; #235 merged #245, D-089; #236 merged #250; the first scheduled run
  2026-12-14; closed 2026-12-14)
- [x] T25: Page: per-monitor map + track-record charts, **second on the cut line**
  (split 2026-12-10: #278 to #280, #31 the page; #278 merged #281, #279 merged #282, D-097;
  #280 merged #286, D-098, with #284 merged #285 first; #287 merged #289, D-099; the map
  merged #294, D-101; its basemap #296 merged #297, D-102; the charts merged #299, D-103;
  closed 2026-12-12)
- [x] T26: AQS re-scoring of past forecasts, **third on the cut line** (cut by the owner's
  choice, 2026-12-12, D-104: AQS posts a quarter at a time, so no live day has AQS data before
  the freeze; reported as "not evaluated")

Soft waypoints (D-050; signals for the check-in, not deadlines): **11-29** T14 and #78 ·
**12-05** T12b, T15, T16, T17 · **12-12** the check-in: T18–T20, T22, #79, #81 · **12-16**
the rest. Fill-in work goes in gaps or after the freeze: #113, #86 and #87 are done; on
2026-12-02 UTC, #154, #160 and #163 merged (#168, #166, #167), and #158 merged (#162) and was
applied; the 12-03 06:00 forecast read its model pointer with no access error. On 2026-12-03
UTC, #171 and #174 merged (#172, #175; #174 applied), and the `semver` fix, #164, took its
7-day path (#176). T19 merged (#179), then #178 (#181): the suite back under 35 s.

### Check-in (Sat 2026-12-12, D-050)

- [x] Keep the cut line or move it later, once: by progress and the owner's free time only,
  never by scores; at most one week, and the freeze moves with it; a new D-entry that day
  (kept: cut line 2026-12-16, freeze 2026-12-23; D-105, #306)

### Checkpoint C: Cut line (2026-12-16)

- [x] Every open issue labelled `fill-in` moves to milestone D (D-050 allows it after the
  freeze); the issues left open in C are the unfinished required work (2026-12-16: #160 moved;
  #79 and #81 moved too, their phase-3 boxes done and the open ones T27's and T29's output, so
  no required work is left in C)
- [x] Anything unfinished from T21, T25, T26 is cut in that order, by calendar, and reported as
  "not evaluated" or "deferred" (T21 and T25 finished; T26 cut on 2026-12-12, D-104)
- [x] Every remaining variant has CV results; no test numbers seen anywhere (2026-12-16: all
  six of D-010's variants have CV forecasts covering 2019 to 2024 only; every test-period key
  in `results.json` is null)

### Phase 4: Freeze and delivery (prepare to 2026-12-23; the test read and delivery after)

Until the freeze, only work that can't move a number: T27's code, built and proved on a known year;
the live snapshot's builder (#366), ready before T29's window ends; the write-up's prose drafted
with its numbers as macros. The watchdog drill runs on the 12-23 run, just after the window. The
2025 test is read once, at the freeze, at the owner's go; after it, only fixes, delivery and the
write-up (D-014). (Corrected 2026-12-16: the diagram and time budget had T27 and T28 before the
freeze, against D-014 and both issues.)
(Corrected 2026-12-16, owner's choice: the drill moved just after T29's window, to the
Wed 12-23 run. The 14 records run 12-10 to 12-23, the last written by the 12-22 run, so a failed
drill then costs nothing and the 14 days hold no manual act.)
(Corrected 2026-12-16, D-114: day T is scored by the run on T+2, so the snapshot, as of 12-23,
is built once after the Fri 12-25 run scores that day, at the owner's go; its builder merged
in #370.)

- [ ] T27: Final test, read once (guarded) → `results.json`
  (labels, D-106: a site-day is scored only where its own AQS ID has a label, as in CV; 140 of
  3,650 have none, among them Durango's 8 days filed under a temporary ID, skipped, and South
  Phoenix's 42-day outage; the write-up names both)
- [ ] T28: Write-up: README + docs chapters from `results.json`; how v2 fixes v1's mistakes, in
  prose. Then, at the owner's go, one PR turns `REPORT_LIVE` on with the two links and the
  report's trigger paths (D-096)
- [ ] T29: Live acceptance: 14 consecutive days + a deliberate watchdog drill
- [ ] T30: Retire v1: make the old repo private (D-002) · *owner approves*

### Checkpoint D: Complete

- [ ] All 9 success criteria in SPEC.md are met, each with evidence linked from its issue

## Definition of Done (every task, on top of its own acceptance criteria)

The skill's shared `definition-of-done.md` wasn't installed, so this is ours, from the owner's rules:

1. Its check was written first and fails without the change (where the task has code).
2. Lint, `mypy --strict`, the core tests and the secret scan are green in CI on the PR.
3. Branch per issue → PR → the owner asks to merge; the task is done **only once merged**.
4. No secrets, credentialed URLs or test-period results in code, logs, outputs or commits.
5. The journal has an entry for the session; any new decision is in DECISIONS.md.
6. New work found along the way gets its own issue; it is never a silent addition. Every new
   issue gets, when it is opened, its milestone and its phase label on GitHub, the same
   milestone in `todo.md`, and the `fill-in` label if D-050 makes it one (owner, 2026-12-09).

## Time budget (estimates are a guide, not a cap)

| Window | Owner hours available | Planned |
| --- | --- | --- |
| 2026-11-18 → 11-25 | about 20 h | Phase 0 (about 2 h, owner) + Phases 1–2 (review and decisions; agent-heavy) |
| 11-26 → 12-16 | about 30 h | Phase 3 |
| 12-17 → 12-23 | about 10 h, shared with the next row | Phase 4's preparation: T27's code built and proved (merged #367), the live snapshot's builder (#366) before the 12-22 run, T28's prose drafted; T29's drill on the 12-23 run |
| From 12-23 (freeze) | as needed | T27's single test read at the owner's go, then T28 finished; the live snapshot after the 12-25 run (D-114); T29 runs on the calendar (14 days of evidence, the cost check after the month ends), then T30 |

## Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| AirNow limits or history worse than assumed | High | T0a reads the real limits first; cache hourly data; nationwide file products as a fallback |
| Prefect Hobby limits (5 deployments, 500 min) or a plan change | Med | Deployment budget: daily forecast, weekly drift, plus spares; minutes alarm at 300; ECS fallback (D-011) |
| AQS bulk download slow or rate-limited | Med | T13 starts early, in the background, resumable and idempotent per year and site |
| Zensical beta breaks the build | Low | Pin the exact version; written fallback (D-016) |
| Training/serving skew larger than expected | Med | It's measured (T22) and reported, not hidden |
| Time-zone or DST bugs in the issue time | High | One `timeutil` home + property tests in T3, before any data code |
| AirNow rewrites hourly files for ~7.7 h after the hour (found in T6) | Med | Strict issue-time cut: rows published after 06:00 are dropped and counted; a property test proves they can't change a forecast (D-034) |
| Open-Meteo counts a long request as many calls (a site-year is about 26) and limits each minute, hour and day | Med | A budget for every window at half the free limit, with a property test (T14; a first run that paced only the hour hit the minute limit, D-051) |
| Weather leakage: an archived forecast published after the issue time | High | The 72-hour rule (D-051), checked as "published before" by a property test on every day 2009–2030 |
| Double publish on retry or watchdog | High | S3 conditional write + an idempotency test that fails at each step in turn (T6, T9) |
| Accidental test peek | High | `final_test.py` guard + a CI check that no test-period metrics appear elsewhere (T16, T27) |
| AirNow monitors don't map cleanly to AQS sites | High | Explicit site mapping in T5; unmatched monitors excluded and counted; a validation check |
| Training labels measured differently from live (filter vs continuous) | High | AQS labels restricted to the hourly continuous types AirNow reports (T5, OQ-8) |
| Long-lived AWS key outside AWS (Prefect Managed) | Med | Keyless if supported, else a narrow key rotated every 90 days (D-024) |
| Publishing data the terms don't allow | Med | T0a checks the AirNow data-use guidelines; T7 depends on it |

## Parallelization

- **Owner (Phase 0)** runs in parallel with T1–T3.
- **T4 (city check)** runs first in Phase 2 (metadata only, about 1–2 h); the rest of the skeleton
  reads the city from config.
- **T13 (bulk download)** runs in the background as soon as the city (T4) and the AQS client (T5)
  exist.
- **T18–T21** are independent in code, but run in the declared order so the cut line works.

## How we work (D-023)

The agent implements most tasks and explains every PR in plain terms. The **owner runs the first
use of each new tool** from a step-by-step guide: Terraform (T3b), the Prefect deploy (T8), the
first MLflow run (T18), the first Evidently report (T24), and the AWS console checks (T0c).
Commits, pushes, PRs, merges, issue creation and every outside-world change happen only when the
owner asks.

## Open questions

- Settled since the spec: OQ-1 → D-004 and D-025 (AirNow, T0a), OQ-3 → D-018 (Terraform), OQ-4 →
  D-026 (Python 3.12, T1), OQ-6 → D-019 (06:00, D+1), OQ-7 → D-020 (skills in the repo).
- OQ-5 (city thresholds) → D-006, frozen in T4. OQ-8 (AQS daily rules) → D-032, in T5.
- OQ-2 (MLflow backend) → D-066 (T17, 2026-12-01). The v1 S3 buckets → listed in T0c, deleted
  early on 2026-11-25 (D-061). None open.
- The skill's shared `references/definition-of-done.md` wasn't installed with the skills; ours is
  above. Worth noting for the skills trial (D-001).
