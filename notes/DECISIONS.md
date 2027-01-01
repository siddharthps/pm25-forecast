# Decisions log

Settled decisions with their reasons. One home per decision. Change a decision only with a new entry
that replaces the old one; never edit history. Session narrative goes in [JOURNAL.md](JOURNAL.md).

Format: **ID · date · decision**, then *Why*, *Alternatives*, and *Status*.

---

## D-001 · 2026-11-18 · Trial `addyosmani/agent-skills` at project level, not globally

- **Why:** Evaluate the 25 skills on this one project before letting them affect every project. If
  the trial goes well, install them globally then.
- **Alternatives:** Global install. This was done first and then undone at the user's request.
- **Status:** Active. They were installed into `MLOps Final Project/.claude/skills`, with
  `skills-lock.json` pinning commit `39b723c`. Where they should live is open question Q-1.

---

## D-002 · 2026-11-18 · Rebuild in a new public repo; make the 2025 repo private

- **Why:** The 2025 code has fundamental flaws (a random split on time-series data, model selection
  on the test set, a "forecast" that only backfills). Readers judge on first impressions, and anyone
  browsing the old code would see those flaws before any explanation. Making it private (rather than
  deleting it) also hides the old personal-email commits, keeps the history for the owner, and can
  be reversed.
- **How v1 is shown:** Only as prose. The new repo's docs describe what v1 got wrong and how v2
  avoids it, with no link to the old code.
- **Alternatives:**
  - Same repo with a `v2025` tag and a comparison page. This was my first recommendation, rejected
    because of the first-impression risk.
  - Delete the old repo. Rejected because it cannot be undone.
- **Status:** Agreed. Not done yet: creating the new repo and switching the old one to private
  both change public state, so each waits for an explicit go-ahead.
  *Refined 2026-12-16 (#34, D-116):* v1's prose lives on one page, `docs/v1.md`, and nowhere
  else in the write-up; the evidence for its claims stays in a private, uncommitted note.
- **Carry over:** These notes (`notes/JOURNAL.md`, `notes/DECISIONS.md`) move to the new repo.

---

## D-003 · 2026-11-18 · The project's intent is confirmed (see INTENT.md)

- **Decision:** It is a live portfolio project for interviewers and also a learning project. It
  produces next-day PM2.5 forecasts for one city chosen on data merit, shown on a public page. The
  budget is under about $5 a month, with no always-on servers and a scheduler more reliable than
  GitHub cron. Prefect, MLflow, Evidently and AWS stay because learning them is a goal. Models go
  from a baseline to classical models to simple deep learning (under 6 hours of training each). The
  work is a fresh rebuild. Full text: [INTENT.md](INTENT.md).
- **Why:** Settled in an interview-me session. Two points the owner overrode:
  - **Keep Prefect and Evidently** even where simpler options would do, because learning them is a
    goal.
  - **GitHub cron is not the production scheduler**: in a previous project it fired late or not at
    all, and a Cloudflare Worker was needed as the trigger.
- **Settles:** Q-2 (purpose), Q-3 (a real next-day forecast, not a backfill), Q-5 (a fresh rebuild).
  Q-4 is partly settled: AWS stays and GitHub Actions is for CI only. *Which* reliable scheduler to
  use (for example Prefect Cloud or AWS EventBridge Scheduler) goes to the spec, after checking
  current free-tier limits.
- **Status:** Active.

---

## D-004 · 2026-11-18 · Train on EPA AQS history; forecast live from AirNow; measure the gap

- **Decision:**
  - Train on validated EPA AQS daily PM2.5 (back to 2009).
  - Forecast live from AirNow observations, which are hourly and preliminary.
  - Measure the AirNow-vs-AQS difference on the period where both exist, and report it.
  - Score the public track record against AirNow the next day. Re-score each forecast against AQS
    once validated data arrives, and show both scores.
- **Why:** AQS cannot drive a live forecast. Submissions are due by the end of the following
  quarter, and EPA says the AQS API does not host real-time data and points to AirNow. AQS gives
  the deepest, cleanest history. Treating the preliminary-vs-validated difference openly is a real
  production-ML issue worth showing.
- **Sources (checked 2026-11-18):** RAQSAPI "Timeliness of AQS data" vignette; aqs.epa.gov "About
  AQS data"; docs.airnowapi.org web services and FAQ.
- **Alternatives:**
  - AirNow only: consistent data, but the history depth is unconfirmed.
  - OpenAQ: an extra intermediary, and its rate-limit docs contradict each other.
- **Facts confirmed 2026-11-18** (read by the owner from the logged-in AirNow docs; the Data Use
  Guidelines PDF read directly):
  - **Rate limit:** up to **500 requests per hour** for both the hourly (`/Data`) and the daily
    (`/DailyData`) bounding-box web services. After that, an error until the next hour.
  - **API history window:** not stated. The docs note that raw ozone is returned "for all dates in
    2019 and years prior", which suggests multi-year history. To confirm with one live call in T5.
    The third-party "about 45 days" claim is likely wrong.
  - **Hourly file product:** `HourlyAQObs_yyyymmddhh.dat` at `https://files.airnowtech.org`
    (directory `/?prefix=airnow/YYYY/YYYYMMDD/`), updated hourly, **available from 2019-05-28**.
    The fields include **`AQSID`** (the AQS site ID, which gives a direct AirNow↔AQS mapping for
    T5), `Latitude`, `Longitude`, `GMTOffset`, `ValidDate`, `ValidTime`, `PM25` and `PM25_Unit`.
    The units vary, so they must be checked per row.
  - **Overlap for measuring the gap:** AirNow files from 2019-05-28 against AQS, which gives about
    6.5 years.
- **Status:** Active. Display obligations from the Data Use Guidelines → D-025. The gap's
  period and rule: D-077 (2026-12-04). *2026-12-12 (#32, D-104):* the AQS re-score of live
  forecasts is cut; live scores stay AirNow only, and the gap is measured on history.
  - *2026-11-19 (T5):* the live input uses the **hourly file product**, which needs no key and
    carries `AQSID`. The planned API history check wasn't needed, so the API window is still
    unconfirmed. Checked on a real file: `PM25` is the raw hourly value, times are UTC, and each
    file is published about three hours after its hour (see `observations/airnow.py`).

---

## D-005 · 2026-11-18 · Target: next-day 24-hour mean PM2.5 per monitor, one pooled model

- **Decision:**
  - Target: tomorrow's 24-hour mean PM2.5 (µg/m³, local calendar day) at each monitor in the
    chosen metro area.
  - One model, pooled across monitors.
  - The public page shows a city summary (the median across monitors), its AQI category, and a
    per-monitor map.
- **Why:** A city-wide average changes meaning whenever a monitor is added or retired, while a
  per-monitor target stays well defined. Pooling gives more training rows. A continuous target keeps
  information that AQI categories throw away, and the categories can still be derived for display.
- **Alternatives:**
  - City-wide mean: rejected because it drifts with the monitor set.
  - AQI-category classification: rejected because it loses information and the classes are badly
    imbalanced.
- **Status:** Active. Settled since:
  - SPEC § Key definitions sets a valid day at ≥ 18 of 24 hours, with POCs averaged per hour.
  - The local-day zone is the `city_tz` setting (T3, #7), fixed when T4 picks the city.
  - AQS's daily-record rules: settled by D-032 (labels from hourly data with this rule; T5).
  - *2026-12-31 (#34):* the page's city figure is the highest monitor, by EPA's document, not the
    median (D-036, 2026-11-19; this line was missed then).

---

## D-006 · 2026-11-18 · Choose the city with a data check declared in advance

- **Decision:** The spec fixes the criteria and thresholds before any data is looked at. A small
  first task then scores 3–4 candidate metro areas (Chicago plus, for example, Salt Lake City,
  Los Angeles and Phoenix) on **data coverage only, never on model results**. Chicago wins ties.
- **Draft criteria** (made final in the spec, then frozen):
  - at least 5 PM2.5 monitors active in both AQS and AirNow;
  - at least 8 years of AQS history;
  - at least 75% daily completeness;
  - a real share of high-PM days (wildfire smoke or inversions);
  - Open-Meteo and CAMS coverage.
- **Why:** Fixing the criteria first stops the choice drifting toward whatever looks impressive.
  This is the same discipline as fixing the evaluation split before seeing results.
- **Alternatives:**
  - Keep Chicago without checking: coverage problems could surface after code depends on it.
  - Pick another city on reasoning alone.
- **Frozen criteria (owner-approved 2026-11-18, T4 #9, committed before any candidate data was
  fetched):**
  - **Candidates:** the CBSAs (metro areas) of Chicago, Salt Lake City, Los Angeles and Phoenix.
    AQS's `list/cbsas` gives the codes. The rest of the lists isn't candidate data.
  - **Data:** AQS parameter 88101 (PM2.5, local conditions), **continuous hourly instruments only**
    (sample duration 1 hour). Days flagged as exceptional events (for example wildfire smoke) are
    **kept**.
  - **Monitor:** one AQS site; co-located instruments (POCs) at that site count as one monitor.
  - **Valid day:** at least one hourly instrument at the site reported **≥ 18 of 24 hours** that
    day (local day, as AQS daily summaries are).
  - **Good year:** **≥ 75%** of that calendar year's days are valid days.
  - **Qualifying monitor:** all three of these hold.
    - It has **≥ 8 good years** in 2009–2024.
    - **2024** is one of them.
    - Its AQS site ID appears for PM2.5 in AirNow's monitoring-site list on the day the check runs.
  - **A city passes** if it meets all four rules below.
    1. **≥ 5 qualifying monitors.**
    2. **Bad-air share ≥ 0.5%.** That is, ≥ 0.5% of valid monitor-days in 2009–2024 at the
       qualifying monitors have a daily mean **above 35.0 µg/m³**, the 24-hour primary NAAQS
       (EPA NAAQS table, read 2026-11-18). A site's daily mean is the mean of its instruments'
       daily means.
    3. **Test year present:** **≥ 5** qualifying monitors have **2025** as a good year. Only day
       counts are used. 2025 PM values are dropped as they are read, and never stored, printed or
       scored (D-008).
    4. **Weather coverage:** one request each to Open-Meteo and CAMS at the CBSA's centre returns
       data.
  - **Choice:** **Chicago, if it passes.** Otherwise, the passing city with the most qualifying
    monitors. Ties are broken by the higher bad-air share. If no city passes, stop and bring the
    scored table to the owner (no rule is relaxed silently).
- **Clarifications (made before any candidate was scored; each committed before the scoring
  script ran):**
  - *2026-11-18, owner:* "appears for PM2.5 in AirNow's monitoring-site list" means a row in
    `Monitoring_Site_Locations_V2.dat` with `Parameter = PM2.5` and **`Status = Active`**, matched
    on `AQSID` (the 9-digit state + county + site code). The list also carries inactive sites,
    and D-006's draft said "active in both".
  - *2026-11-18, field mapping (checked on Charlotte, CBSA 16740, not a candidate):* an "hourly
    instrument" is an AQS daily-summary row with `sample_duration_code = "1"` ("1 HOUR"), and its
    `observation_count` is the number of hours reported that day. The `24-HR BLK AVG` rows (code
    `X`) are AQS's derived per-standard summaries and aren't counted again.
  - *2026-11-18, CBSA codes:* the candidates are pinned to the current OMB codes **Chicago 16980,
    Salt Lake City 41620, Los Angeles 31080, Phoenix 38060**. Each is checked against AQS's
    `list/cbsas` name.
    - AQS's list also carries **31100** "Los Angeles-Long Beach-Santa Ana, CA". Census's
      December 2009 delineation (`list1.txt`) shows 31100 made of Los Angeles and Orange
      counties. Since February 2013, the same two counties are 31080 "Los Angeles-Long
      Beach-Anaheim" (Census Feb 2013 `list1.xls`; BLS OEWS area definitions, May 2025).
    - It's the same area renumbered, so 31080 is used. If an LA year returns no rows under 31080,
      that year is fetched under 31100, and the fallback is recorded in the result.
  - *2026-11-19, a new event label (no scoring had happened):* the first live run stopped, as
    designed, on the unknown `event_type` "Concurred Events Excluded" in Chicago's data.
    - Every such hourly row has an "Events Included" twin for the same instrument-day (20,857
      pairs; labels counted, no values read).
    - So it's an *excluded* version and is dropped. The included version is kept, as the frozen
      rule says. Any other new label still stops the check.
  - *2026-11-18, weather "centre":* the CBSA's centre for the weather check is the mean position
    of its PM2.5 monitors in the AQS rows (AQS's CBSA list carries no coordinates).
- **Status:** Active. Criteria **Frozen** (above). Settles Q-6 once the check has run.

---

## D-007 · 2026-11-18 · Weather: observed for training, forecasts as issued for test and live

- **Decision:**
  - **Training** uses observed weather (Open-Meteo Historical Weather API, ERA5 reanalysis) across
    the full AQS history.
  - The **test period** and **live forecasts** use weather *forecasts as they were issued*
    (Open-Meteo Previous Runs API for test, the Forecast API for live). The test score therefore
    reflects what is available in production.
  - A comparison variant is declared now: **trained only on archived forecasts** (from 2024-01,
    when most variables start), so the cost of the training/serving skew is measured, not assumed.
- **Why:** In production only tomorrow's forecast exists. Training on observed weather and also
  testing on it would leak future information and overstate skill. The Previous Runs API keeps
  forecasts at fixed lead times (`_previous_day1` is the forecast made 24 hours before the valid
  time), which lets us rebuild "what we would have known".
- **Sources (checked 2026-11-18):** open-meteo.com docs (Previous Runs API, Historical Forecast
  API, Air Quality API) and terms (non-commercial: under 10,000 calls a day; CC BY 4.0 attribution;
  CAMS attribution for air-quality data).
- **Alternatives:**
  - Archived forecasts only: under 3 years of history, too thin for the deep-learning models.
  - No weather: likely weak, and cannot anticipate weather-driven changes.
- **Status:** Active. The variables, the live run's forecast and the lead-time mapping are
  settled in D-051 (2026-11-23). The variant's folds and comparison: D-077 (2026-12-04).

---

## D-008 · 2026-11-18 · Split: develop on 2009–2024, test on 2025 (read once), then live

- **Decision:**
  - **Development:** 2009-01-01 to 2024-12-31. All tuning and model choice happen here, using
    rolling-origin CV (expanding window, one validation fold per year 2019–2024, 1-day embargo
    between train and validation).
  - **Test:** 2025-01-01 to 2025-12-31. It is read **once**, at the research freeze, by one script
    in one place. No test numbers are printed or logged during development.
  - **Live:** the public track record from launch is a second, truly out-of-sample test.
- **Why:** The test is a full year, so every season counts, and 2025 lies inside the period with
  archived forecasts (D-007). The v1 failures this prevents: a random split on time series, and
  model choice based on test RMSE.
- **Note:** The forecasts-only variant (D-007) gets only 2024 for training before the 2025 test.
  It measures the skew; it is not a serious contender.
- **Alternatives:**
  - A 6-month test: rejected because it covers only part of the seasonal cycle.
  - Live only: rejected because there would be no score at launch.
- **Status:** Active. **Frozen:** never changed after results are seen.
  *Refined 2026-12-01 (D-065), before any CV result:* the embargo drops each fold's last
  training day, so every validation year is whole.

---

## D-009 · 2026-11-18 · Headline metric is MAE; three baselines to beat

- **Decision:**
  - **Headline metric:** MAE (µg/m³) on the next-day per-monitor mean, pooled across monitors.
  - **Also reported, but never used to choose a model:** RMSE; a skill score against persistence
    (1 − MAE_model / MAE_persistence); recall on days rated "Unhealthy for Sensitive Groups" or
    worse.
  - **Baselines,** all scored on the same rows:
    1. **Persistence:** tomorrow's value equals today's.
    2. **Climatology:** each monitor's development-period mean for that day of year, smoothed.
    3. **CAMS:** the Open-Meteo/CAMS global PM2.5 forecast at the monitor's location. This is the
       outside physics-based bar, available from 2022-08, so it covers the 2025 test year.
- **Why:** PM2.5 is right-skewed, so RMSE is driven by a few smoke days. MAE reads as "µg/m³ off
  on a typical day". The extreme days still count through RMSE and the recall figure, which are
  reported but not used for selection.
- **Alternatives:**
  - RMSE with persistence only.
  - MAE with persistence only: rejected because it drops the CAMS comparison, which is the most
    convincing bar to beat.
- **Status:** Active. **Frozen.** Persistence on a thin day (a monitor without a valid D−1 is
  skipped and listed, never filled from an older day): D-034.
  *Refined 2026-11-21 (D-045):* a reported-only 95% interval and verdict per baseline;
  the metrics and the selection are unchanged.
  *Noted 2026-12-31 (#34):* RMSE is computed in every CV report but isn't in `results.json`, so
  no page shows it, and the forecast page no longer says one does. Adding a 2025 RMSE now would
  be a new test output after the single read (D-008).
  *Noted 2026-11-24 (D-052):* the CAMS history is stitched from each run's first 12 hours, so
  the test's CAMS bar is stronger than CAMS was live; the gap is measured and stated, the
  baseline unchanged.
  *Refined 2026-12-01 (D-065), before any CV result:* inside CV, the rows every forecast is
  scored on, and climatology built from each fold's training rows with a ±15-day window.
- **Clarification (2026-11-18, before any result was seen; no change to the decision):**
  **Persistence** means *the forecast for D+1 equals the last complete day's observed mean, which
  is D−1*. At the 06:00 issue time (D-019), day D is not yet observed, so using D would leak. In
  effect this is two-day persistence, and it is what any honest forecaster would have at 06:00.

---

## D-010 · 2026-11-18 · Six model variants, declared before any results

- **Variants**, all on the same features, rows and CV folds:
  1. **Ridge** (linear sanity check)
  2. **Random Forest**
  3. **XGBoost**
  4. **LightGBM**
  5. **LSTM**: small, over the last 14 days of PM and weather
  6. **TCN** (temporal CNN): small, same 14-day window
  - Plus the forecasts-only training variant from D-007, used to measure skew. It is not eligible
    for the headline.
- **Selection rule (frozen):** the headline model has the **lowest mean CV MAE over the 2019–2024
  folds**; on a tie (within one standard error), the simpler model wins (order: Ridge < RF <
  XGBoost/LightGBM < LSTM/TCN). The 2025 test is read once, after selection, and **never** changes
  the choice. No variant may be added after the first CV result is seen.
- **Budget:** each variant must train in **under 6 hours on the owner's PC CPU**, including its
  tuning search. Time one small run before any full search.
- **Why:** One model from each family. Two gradient-boosting libraries and two deep-learning
  architectures allow like-for-like comparisons, so "DL vs GBM" doesn't rest on one architecture.
  The owner added XGBoost and RF to my four-model proposal.
- **Alternatives:** Adding a Temporal Fusion Transformer: rejected because it is heavy to tune, may
  exceed 6 hours on CPU, and the owner would rather understand each model than add more.
- **Status:** Active. **Frozen.** *2026-12-02:* "within one standard error" is defined, before any
  model's CV result, as the paired standard error (D-073); the rule is unchanged.
  *2026-12-04 UTC (owner's choice):* the LSTM's and the TCN's window, given above as 14 days, is
  tuned over 7, 14 and 28 days by nested CV (D-075, D-076), each grid chosen before that model's
  first result, 14 included. Neither entry said so at the time (found at T21's close). The six
  variants, the selection rule and the budget are unchanged.
  *2026-12-06:* a tie between two candidates of the same rank (XGBoost and LightGBM, LSTM and
  TCN) goes to the lower mean CV MAE (D-081); the rule is otherwise unchanged.

---

## D-011 · 2026-11-18 · Scheduling: Prefect Cloud runs the job; an AWS watchdog backs it up

- **Decision:**
  - **Primary:** a Prefect Cloud schedule runs the daily flow on a **Prefect Managed** work pool
    (free Hobby plan).
  - **Backup:** an **AWS EventBridge Scheduler** rule, about 2 hours later, starts a small
    **Lambda**. If today's forecast record is missing from S3, it triggers the Prefect deployment
    through the Prefect API. If that also fails or times out, it sends an email through **SNS**.
  - **At most once:** the forecast is written with an S3 conditional write (create only if absent),
    keyed by forecast date. A second trigger cannot publish twice.
  - **Done** is defined by that S3 record, never by a local file or by Prefect's own run state.
- **Why:**
  - It is the lightest setup, and the code runs in one place (the owner's "run it in one place"
    rule).
  - Prefect is used as a real orchestrator (a learning goal).
  - The backup is independent of Prefect's scheduler.
  - It costs about $0.
  - It can move later: the work pool is a deployment setting, so moving to AWS ECS is a config
    change, not a rewrite.
- **Facts (checked 2026-11-18, prefect.io/pricing and the Managed docs):**
  - Hobby: 5 deployments, 500 managed minutes a month, 7-day run history, 5 automations.
  - A managed run gets 4 vCPU and 16 GB, uses the official Prefect image plus pip packages, and
    needs its code in a remote location such as git.
  - Custom or push pools appear to be paid-only. That is my reading of the plan table.
  - EventBridge Scheduler: 14 million free invocations a month.
- **Risks:**
  - Prefect's free plan could change. Moving to ECS is the fallback.
  - The flow must stay well under 500 minutes a month.
  - 5 deployments is a hard cap, so plan which flows get one.
- **Alternatives:**
  - AWS runs the job and Prefect observes: rejected because it needs a second execution path for
    the backup and more setup.
  - Two full triggers where the first wins: rejected because the code would run in two places.
- **Status:** Active. Settles Q-4b. S3 conditional writes: verified against AWS's docs and on real
  S3 in T6, recorded in D-034. Still to verify (T9): how a Lambda calls the Prefect API (key stored
  in SSM Parameter Store as a SecureString). *2026-11-20 (T9, D-041):* settled. The Lambda POSTs
  to the deployment's `create_flow_run` with a Bearer user API key read from SSM, and an
  idempotency key per target day. The owner's drill confirms it on Prefect Cloud.

---

## D-012 · 2026-11-18 · Public page on GitHub Pages; data as public JSON in S3

- **Decision:**
  - A static site (HTML plus a small pinned chart library) served free with HTTPS by
    **GitHub Pages**. CI deploys it only when the page code changes.
  - Each day the flow writes small **derived** JSON files (today's forecast, recent actuals,
    scores) to a **separate public-read S3 prefix**, which the page fetches (CORS limited to the
    Pages origin).
  - Raw or licensed data, models and anything private stay in private S3.
- **Why:** No daily bot commits, the page and its data are cleanly separated, and it costs about
  $0. It follows the "keep private and public outputs apart" rule. Secret-scan any public output
  before writing it.
- **Alternatives:**
  - S3 + CloudFront: more setup, and more ways to misconfigure a public bucket.
  - Streamlit Community Cloud: free apps sleep, so a slow wake-up for interviewers, and hosting
    terms change.
- **Status:** Active, **refined by D-028**: the public JSON lives in its own bucket, not a prefix of
  the private one. Attribution must appear on the page: EPA AirNow and AQS, Open-Meteo
  (CC BY 4.0) and CAMS. The public files' contents (`latest.json`, `history.json`), the page and
  its go-live gate: D-036.

---

## D-013 · 2026-11-18 · Monitoring: daily scoring, weekly drift, retraining by hand

- **Decision:**
  - **Daily:** score yesterday's forecast against AirNow and update the public track record.
    Re-score against AQS when validated data arrives (D-004).
  - **Weekly:** an Evidently drift report comparing recent model **inputs** with the training
    data, linked from the page. Calendar features (year, day of year) are excluded from drift
    checks, because they always drift by construction (a v1 bug).
  - **Flags never fail the forecast flow.** A flag emails the owner and opens a GitHub issue.
  - **Retraining** is a manual, logged decision (a journal entry and a decision entry). Trigger
    rule: the rolling 30-day MAE is worse than persistence's for 14 days in a row, or a drift flag
    is confirmed on review.
- **Why:** In v1, drift raised an error that failed the flow and fired almost every time.
  Retraining the deep-learning models is expensive and runs on the owner's PC. Manual retraining
  keeps the free Prefect minutes and deployments for the daily path.
- **Alternatives:**
  - Automatic retraining: needs a safe promotion rule and uses up the free quota. Deferred to V2.
  - Daily scoring only: rejected because it skips Evidently, a learning goal.
- **Status:** Active. *2026-11-20 (T10, D-042):* daily scoring is built. Each day is scored on
  the T+2 morning against settled AirNow data, and its score goes public in `history.json`. *2026-12-08
  (#232, D-086):* the weekly drift rule and its thresholds are set (any one of 17 columns over
  a threshold calibrated on 2009–2024); the weekly job is #234. *2026-12-08 (#233, D-087):* the
  retrain rule is set, with persistence scored beside the model on the same monitor-days.
  *2026-12-08 (#234, D-088):* the weekly job runs as its own deployment, Mondays 07:00 Chicago.
  The page gets the weekly verdict (`drift/latest.json`); the full Evidently report stays
  private (owner's choice). *2026-12-12 (#32, D-104):* the AQS re-score is cut; live scores
  stay AirNow only.

---

## D-014 · 2026-11-18 · Timeline: skeleton by 2026-11-25, research freeze 2026-12-23 (flexible)

- **Decision:**
  - **By Wed 2026-11-25 (America/Chicago):** a crude end-to-end version is live. The persistence
    baseline forecasts daily, the page is up and the watchdog is on.
  - **Weeks 2–5:** validation, features, the 6 variants (D-010), monitoring (D-013).
  - **Research freeze: Wed 2026-12-23** (about 60 hours in total). After it, only fixes,
    delivery and the write-up. The 2025 test is read **once** at the freeze.
  - **Cut line:** if something is not done by **2026-12-16**, cut in this order: the TCN, then
    the per-monitor map, then AQS re-scoring. A cut variant is reported as "not evaluated", never
    silently dropped. Cuts are decided **by the calendar, never by results**.
- **Flexible (the owner's note):** these dates are a plan, not a cap. **Re-evaluate on
  2026-11-25**, when the walking skeleton should be live. Any change becomes a new D-entry made
  **before** any test result is seen.
- **Why:** The owner's rule of a walking skeleton first: in the last project, the delivery path
  was built last and its bugs surfaced three days before the deadline. The freeze stops numbers
  moving under the write-up.
- **Facts:** clock checked 2026-11-18 11:50 CST (17:50 UTC). The PC is on America/Chicago time.
  All dates here are America/Chicago.
- **Status:** Active, refined by D-050 (the 2026-11-25 review, held on 2026-11-23): the dates
  stand, the cut line can move once, at a check-in on 2026-12-12.
  *2026-12-04 UTC:* the TCN, first on the cut line, is evaluated (T21, D-076), so it is not cut;
  the map and AQS re-scoring remain on the line. *2026-12-12:* the map is built (T25, D-101 to
  D-103); AQS re-scoring is cut by the owner's choice (T26, D-104). The check-in kept both
  dates (D-105).

---

## D-015 · 2026-11-18 · Scaffold: uv src layout plus the spec's folders (not CCDS)

- **Decision:** Create the repo with `uv init --package` (the standard Python src layout,
  `pyproject.toml`, `uv.lock`), then add only the folders the spec names (SPEC § Project
  Structure). No empty placeholder folders.
- **Why:** Cookiecutter Data Science (v1's template, v2.2.0 on PyPI) is built for analysis
  projects with `data/`, `notebooks/` and `models/` inside the repo. In v2, data and models live in
  S3 and the repo is a deployable service. v1 shows the mismatch: empty `data/*/.gitkeep` folders
  and 64 MB of `mlartifacts` in the working tree.
- **Alternatives:**
  - CCDS v2 again: familiar, but shaped for analysis, not a service.
  - A third-party service template: brings someone else's tooling choices, which would then need
    undoing.
- **Status:** Active.

---

## D-016 · 2026-11-18 · Docs: Zensical from day zero, pinned, with a separate link checker

- **Decision:**
  - Write the docs with **Zensical**, pinned to an exact version (looked up at setup).
  - Numbers in the prose come from `results/results.json` through Zensical's native `macros` or
    `markdownextradata` support.
  - **A link and anchor checker runs separately in CI**, so the "strict links" rule does not
    depend on the docs tool.
  - **Fallback**, if a beta release breaks the build: Material for MkDocs 9.7.x with `mkdocs<2`.
    Zensical reads `mkdocs.yml` natively, so switching is cheap.
- **Why (checked 2026-11-18):**
  - Material for MkDocs promised critical fixes only until 2026-11-05, and its team moved to
    Zensical.
  - MkDocs 2.0 is a pre-release, incompatible with Material, has no plugin system and offers no
    migration path.
  - Zensical 0.1.2 (2026-11-17) is in beta since 0.1.0 (2026-11-05), with stable planned about
    three months later.
  - It natively supports macros (since 0.0.40, with differences: a new environment per page, only
    `define_env`, no post-build hooks), markdownextradata and table-reader. Custom MkDocs plugins
    do not run.
- **Unconfirmed:** whether Zensical fails builds on broken links or anchors (its docs pages
  returned 404), hence the separate checker. Also its GitHub Pages deploy steps, to look up at
  setup.
- **Alternatives:**
  - MkDocs 1.x + Material 9.7: frozen, so a migration would come later anyway.
  - Sphinx + MyST: very stable, but a heavier config and a different ecosystem.
- **Status:** Active. Re-check Zensical's stable release around 2027-02. *Refined 2026-11-21
  (D-043):* Zensical 0.1.3; its strict build fails on broken links and anchors (the open
  point), and lychee runs offline as the separate checker.

---

## D-017 · 2026-11-18 · The new repo is `siddharthps/pm25-forecast`

- **Decision:** Repo `pm25-forecast`, with the page at `siddharthps.github.io/pm25-forecast`.
  "AirWatch" stays as the project's display name in the docs.
- **Why:** Descriptive, searchable and city-free (the city check could pick somewhere other than
  Chicago). The owner chose this over my recommendation, `airwatch`.
- **Status:** Active. The repo is created in T0d with the owner's go-ahead.

---

## D-018 · 2026-11-18 · AWS infrastructure in Terraform (settles OQ-3)

- **Decision:** All AWS resources (buckets, Lambda, EventBridge Scheduler, SNS, SSM, IAM, budget
  alarm) are defined in Terraform under `infra/`, with remote state in a **versioned private S3
  bucket**. Exact versions of the Terraform CLI and the AWS provider are looked up and pinned.
  Region **us-east-1** (as in v1) unless T0c finds a reason to change. The owner's alert email
  goes in a gitignored `*.tfvars`, never in the repo.
- **Why:** The most widely used IaC tool. Resources are reviewable in PRs and can be rebuilt or
  torn down with one command, which also proves the "under $5" claim. OpenTofu is a drop-in
  alternative if the BSL licence ever matters.
- **Alternatives:**
  - AWS CDK in Python: AWS-only, needs a bootstrap stack and adds Node.
  - Console steps: not reproducible, and drift goes unnoticed.
- **Status:** Active.
  - Terraform 1.17.2 was installed in T0c (checksum and signature verified).
  - The first resources were applied in T3b (#8, PR #41): `hashicorp/aws` 6.73.0, with state in
    `pm25-forecast-tfstate-65bc08`.
  - *2026-12-31 (#34):* made by hand, outside Terraform: the state bucket (T0c), the $5 budget
    (notes/guides/PHASE0.md) and the three SSM parameters (D-041, D-058, D-089). The how-it-runs
    page says so.

---

## D-019 · 2026-11-18 · Issue time 06:00 America/Chicago, forecasting D+1 (settles OQ-6)

- **Decision:** Confirmed as in SPEC § Key definitions. The run starts at 06:00 local on D and
  uses complete observations through the end of D−1 plus the latest weather run published before
  06:00.
- **Why:** History can be rebuilt exactly from whole days, the page updates every morning, and it
  is a genuine next-day forecast.
- **Alternatives:**
  - 18:00 with today's partial data: needs hourly AQS history and exact partial-day matching.
  - Forecasting today instead of tomorrow: rejected because it isn't next-day.
- **Status:** Active. **Frozen:** the T3 property tests hard-code it. AirNow keeps rewriting
  its hourly files for about 7.7 hours; the strict issue-time cut is in D-034.
  - *2026-11-19, kept for Phoenix (owner, D-030):* the issue time follows the publisher's clock
    (the author is in Chicago), not the forecast city's. Phoenix's D−1 ends at 07:00 UTC, and the
    issue is 11:00 or 12:00 UTC, so there's a 4–5 hour margin. Nothing leaks, and the data is
    complete.

---

## D-020 · 2026-11-18 · Skills installed into the new repo and committed (settles OQ-7, Q-1)

- **Decision:** In T1, run `npx skills add addyosmani/agent-skills` at project scope inside
  `pm25-forecast`. Commit `.claude/skills/` and `skills-lock.json` (pinned commit plus hashes).
  Afterwards, delete the copy in the parent folder.
- **Why:** Any session opened in the repo gets the skills, the trial setup is reproducible, and
  the workflow is visible to reviewers. It is still a trial (D-001): a global install only if the
  owner likes them.
- **Note:** The installer copies only skill folders. Shared `references/` (such as
  `definition-of-done.md`) are not installed, so the plan defines its own Definition of Done.
- **Installed 2026-11-18 (T1):** upstream had moved on since the trial install that morning, from
  commit `39b723c` (25 skills) to `8c99fa3` (26 skills, adding `accessibility-engineering`), and 4
  existing skill files had changed. The new script `accessibility-engineering/scripts/audit-a11y.sh`
  was reviewed: it runs `@axe-core/cli` and `pa11y` through `npx` at pinned versions against a
  given URL, and deletes only its own temp folder. The two scripts reviewed earlier are unchanged.
  `skills-lock.json` pins `8c99fa3` with hashes.
- **Status:** Active.

---

## D-021 · 2026-11-18 · Validation is split: a basic report in the skeleton, full classes later

- **Decision:**
  - **T12a (Phase 2, skeleton):** the validation module and report framework, with three problem
    classes from day one: duplicates by site/POC/date, implausible values, and coverage gaps. It
    runs on AirNow and AQS, in both the daily flow and the bulk download.
  - **T12b (Phase 3):** the remaining classes (key reuse, wrong-entity records, reference dates,
    units) and the weather sources.
- **Why:** This is the owner's own rule: validation is its own first module, run on every source
  from the start. In a previous project, bad records surfaced one at a time, the last one in the
  final rebuild. Cost: about +2 hours in week 1.
- **Status:** Active. T12a's rules and severities: D-033. T12b's: D-054.

---

## D-022 · 2026-11-18 · Write-up rules: light version now, expandable

- **Decision:** In T11, before any chapter prose:
  1. A one-page **bottom line** with `results.json` placeholders.
  2. A **chapter outline**.
  3. A one-page **style sheet** covering banned words, the page template, and what goes in docs
     versus notes.

  **Vale** checks the style sheet in CI, with a simple length cap per page. The rest of the
  owner's book discipline (per-section length targets, the chapter-1 review loop) is added only if
  the docs grow past a handful of pages.
- **Why:** The write-up is a README plus about 5 short pages, not a book, but the last write-up
  needed many review passes. The owner asked to start light and be able to expand.
- **Status:** Active. *Refined 2026-11-21 (D-043):* the bottom line is `docs/index.md`, the
  outline `notes/OUTLINE.md`, the style sheet `notes/STYLE.md`; the caps are 400 and 1,000
  words. *Refined 2026-12-16 (#34, D-117):* sections whose results are frozen are drafted
  before the freeze, in verdict-neutral words; a test checks that each page cites its
  decisions. *Refined 2026-12-16 (#34, D-118):* pages name no decision ID; the test
  checks each decision by a phrase.

---

## D-023 · 2026-11-18 · Work mode: the agent builds; the owner drives each new tool the first time

- **Decision:** The agent implements most tasks and explains each PR in plain terms (what changed,
  why, what to look at). For the **first use of each new tool** (first Prefect deploy, first
  Terraform plan/apply, first MLflow run, first Evidently report, first AWS console check), the
  owner runs the commands from a step-by-step guide.
- **Why:** Learning the tools is a stated goal, and doing it at these points teaches what matters
  without hand-writing all the plumbing. It keeps the 2026-11-25 and 2026-12-23 dates realistic.
- **Alternatives:**
  - The agent builds and the owner only reviews: learning would come mostly from reading.
  - The owner builds and the agent guides: the dates would likely move.
- **Status:** Active.

---

## D-024 · 2026-11-18 · Pipeline AWS access: keyless if possible, else a rotated narrow key

- **Decision:**
  - In T8, first check (from current Prefect and AWS docs) whether Prefect Managed runs can assume
    an AWS role without stored keys (OIDC-style federation). If yes, use that.
  - If not, use a **dedicated IAM user** whose only rights are this project's S3 prefixes. Its key
    is stored as a Prefect secret block, rotated **every 90 days** (recorded in
    `notes/TOKENS.md`, with an email reminder).
  - Either way, the docs say plainly which approach is used and why.
- **Why:** Prefect Managed runs outside AWS but must write to S3. The owner's rule prefers
  short-lived credentials. A narrowly scoped, rotated key is the honest fallback.
- **Alternatives:**
  - A rotated key without checking for keyless access: misses a chance to avoid long-lived keys.
  - Routing writes through API Gateway + Lambda: an extra API to build and secure, for a small
    gain.
- **Status:** Active.
  *2026-11-20 (T8, D-040):* settled as **keyless**. Prefect Managed supports AWS web identity
  federation, so the run assumes `pm25-forecast-prefect-run` and no key exists.
  *2026-12-01 (T17, D-066):* the run now only reads under `models/` (the pointer and its model),
  but the policy still allows writes there; making it read-only is #158 (the owner applies).
  *2026-12-01 (#158):* `infra/iam.tf` gives `models/` its own read-only statement (`ReadModels`,
  `s3:GetObject`), keeping it in the listing so a missing pointer reads as absent;
  `infra/tests/storage.tftest.hcl` fails if any write covers `models/`. In force once the owner
  applies it.
  *2026-12-02 (#158):* applied by the owner (#162 merged): policy version 2 allows only
  `s3:GetObject` on `models/`; the final plan shows no changes.
  *2026-12-03 (#158):* checked on the real path: the 06:00 CST scheduled run (Prefect
  `arrogant-crayfish`, 12:01 UTC) wrote the 12-04 record, so it read the absent pointer as
  `NoSuchKey` (the listing works; an access error stops the run) with no access error.

---

## D-025 · 2026-11-18 · The public page follows the AirNow Data Exchange Guidelines

- **Source:** *U.S. EPA AirNow Data Exchange Guidelines* (PDF linked from the AirNow API FAQ,
  "Last Updated August 2025"), read 2026-11-18.
- **Obligations, and how the page meets each one:**
  1. *AirNow data are preliminary, and displays must say so.* → Every page section showing AirNow
     values is labelled **"preliminary, not validated"**.
  2. *Use validated (AQS) data for analysis whenever possible.* → Already the design: training,
     CV and the 2025 test use AQS (D-004, D-008). Live scores are labelled preliminary and
     re-scored against AQS later (T26).
  3. *Credit the state, local and tribal agencies and the EPA AirNow program first.* → A credits
     block naming the reporting agencies for the city's monitors, plus EPA AirNow, linking to
     `airnow.gov/partners`.
  4. *Data, official forecasts and advisories must not be altered; agencies are the forecast
     authority.* → Observed values are shown as received. Derived values (daily means) are
     labelled as derived. Our forecast is labelled **"experimental model forecast, not an official
     air quality forecast"**, with a link to AirNow.gov for official forecasts and advisories.
  5. *Show AQI using the official categories and RGB colours (AQI Technical Assistance
     Document).* → The page's AQI colours come from that document, pinned in one place in
     `site/`.
  6. *Tell the agencies and AirNow that a product relies on the data, and keep contact details
     current.* → **Owner action:** sign the guidelines form and email it to `dmc@airnowtech.org`
     before the page goes public (T7). The agent does not send email.
- **Why:** These are the data provider's terms, and following them visibly is part of the
  "production ML done properly" story.
- **Status:** Active. Added to T7's "done when" list. The AQI rules, the colours' one home and
  the go-live gate are in D-036. *2026-12-12 (#32, D-104):* obligation 2's "re-scored against
  AQS later" is dropped (T26 cut); the obligation is still met as D-104 says.
  *2026-11-20:* obligation 6 is met. The owner emailed the signed form, and AirNow's
  reply is in D-039.

---

## D-026 · 2026-11-18 · Python 3.12, matching Prefect's managed image (settles OQ-4)

- **Decision:**
  - The project targets **Python 3.12** (`requires-python = ">=3.12,<3.13"`, plus a
    `.python-version` file).
  - Ruff `target-version` and mypy `python_version` are set to match.
  - The Prefect deployment (T8) pins the image tag `prefecthq/prefect:3-python3.12`, not
    `3-latest`, so a change in Prefect's default can't silently change the runtime.
- **Evidence (Docker Hub API, 2026-11-18):** `prefecthq/prefect:3-latest` has the same amd64
  digest (`sha256:f4e4f4ff612c…`) as `3-python3.12`; both were pushed 2026-11-13. Tags 3.10
  through 3.14 also exist.
- **Why:** Develop and test on the same Python the daily run uses. Pinning the tag makes a runtime
  upgrade a deliberate change.
- **Status:** Active. Revisit when moving to a newer Python (a new D-entry, and an image tag change
  in T8).
  *2026-11-20 (T8, D-040):* the pin is in `prefect.yaml` (`image:`), checked by a test against
  `.python-version`.

## D-027 · 2026-11-18 · Python dependency updates: a weekly uv-lock job, not Dependabot (T2)

- **Decision:**
  - Dependabot handles **`github-actions` only**, grouped weekly with a 7-day cooldown.
  - Python dependencies are upgraded by `.github/workflows/uv-lock-upgrade.yml`: weekly
    `uv lock --upgrade` with the pinned uv (the `required-version` floor). It opens or refreshes
    one PR on the fixed branch `deps/uv-lock-upgrade`.
  - PRs opened with `GITHUB_TOKEN` don't trigger workflows, so the job then runs
    `gh workflow run ci.yml --ref deps/uv-lock-upgrade` (`workflow_dispatch` is the documented
    exception). The checks land on the PR's head commit. No extra credential is stored.
  - `tests/unit/test_ci_config.py` enforces all of this.
- **Evidence (2026-11-18):** The GitHub docs source (`github/docs`,
  `data/reusables/dependabot/supported-package-managers.md`) lists `uv` for version and security
  updates. `dependabot-core` regenerates `uv.lock` by running uv, and its `uv/Dockerfile` copies
  **uv 0.13.7**. Our `[tool.uv] required-version = ">=0.13.9"` would make every Dependabot uv run
  fail. This is inferred from uv's documented `required-version` behaviour, not observed.
- **Options rejected:**
  - Lowering the floor to Dependabot's uv: local, CI and Dependabot could resolve differently,
    and the floor would follow Dependabot's release pace.
  - A GitHub App or a PAT for CI on the bot PRs: both are extra credentials, and a PAT expires.
- **Needs (owner, one-off):** Settings → Actions → General → "Allow GitHub Actions to create and
  approve pull requests".
- **Status:** Active, except the CI trigger: D-049 replaces the `GITHUB_TOKEN` and dispatch
  with a GitHub App token (2026-11-23). Revisit if Dependabot's bundled uv reaches our floor and
  we want native updates (a new D-entry). Security alerts for uv still come from the dependency
  graph.

## D-028 · 2026-11-18 · Public JSON in its own bucket, not a prefix of the private one (refines D-012)

- **Decision:**
  - **Private bucket `pm25-forecast-data-65bc08`:** all four S3 Block Public Access settings on.
  - **Public bucket `pm25-forecast-public-65bc08`:** derived JSON only.
    - Anonymous `s3:GetObject` on objects, granted through the bucket policy.
    - No listing, ACLs still blocked, and CORS limited to the Pages origin.
  - The pipeline policy may put only `*.json` objects there.
  - `infra/tests/storage.tftest.hcl` enforces all of this on every plan.
- **Why:**
  - Block Public Access is set per bucket. A public prefix inside the private bucket would need
    the bucket-wide policy blocks off. Then only a policy statement would keep `raw/`, `records/`
    and `models/` private, and one mistake could publish licensed or private data.
  - With two buckets, the worst a misplaced key can do is fail to appear on the page. This follows
    the owner's rule to keep private and public outputs apart.
- **Facts:** The account has no account-level Block Public Access configuration (read-only
  check, 2026-11-18), so a public-read bucket is possible. Adding an account-level block later
  would break the page.
- **Alternatives:** A public prefix in one bucket, as D-012 literally says. Rejected for the
  risk above.
- **Status:** Active. Owner's choice, 2026-11-18. Refined by D-100 (2026-12-11): the pipeline may
  also list the public bucket, so a missing key reads as 404.

## D-029 · 2026-11-18 · `ruff format` skips the vendored skills (scoped, not loosened)

- **Decision:** `[tool.ruff.format] exclude = [".claude/skills/**"]` in `pyproject.toml`. Ruff
  *lint* coverage is unchanged, and so is formatting of every file the project owns, including
  Python code blocks in our own Markdown.
- **Why:**
  - `ruff format` also formats Python code blocks inside Markdown, and one upstream skill file
    failed.
  - Those files are copied from upstream and not edited here (D-020). Reformatting them would
    fork them from their source and make updates noisy.
  - The rule "fix the cause, never loosen the check" is about our own output. These files aren't
    ours.
- **Rule refined (owner, 2026-11-18):**
  - The owner's global CLAUDE.md and SPEC § Boundaries now allow scoping one check away from
    files the project doesn't own, recorded as a D-entry.
  - Whole checks and rules are never relaxed.
- **Status:** Active. Owner accepted, 2026-11-18. *Refined 2026-11-20 (#55, D-037):* the
  `.claude/skills/**` exclusions in markdownlint and `ruff format` now list exactly the vendored
  skills in `skills-lock.json`, so our own skills (`delete-comment`) stay checked; a test keeps
  the lists in step with the lock. *Refined 2026-11-24 (D-056):* releases wait 7 days in the job.
  *Refined 2026-11-24 (D-058):* the watchdog starts the weekly lock run on Mondays.
  *Refined 2026-12-16 (D-113):* the lock PR waits for the test read's results to merge.

---

## D-030 · 2026-11-19 · The city is Phoenix (settles Q-6, by the frozen D-006 check)

- **Decision:** AirWatch forecasts the **Phoenix-Mesa-Scottsdale, AZ** metro area (CBSA
  **38060**). `city_tz` is `America/Phoenix` (no daylight saving time).
- **Why:** it is the only candidate that passed every frozen D-006 rule. The run was
  `scripts/city_check.py` on 2026-11-19, 03:19–03:34 UTC, with the AirNow site list of the same
  day. The rules and all their clarifications were committed first (`4390340` … `0570c91`).

  | City | CBSA | Qualifying monitors | Bad-air share | Good 2025 | Weather | Result |
  | --- | --- | --- | --- | --- | --- | --- |
  | Chicago | 16980 | 3 | 0.44% | 3 | yes | fails: monitors, bad-air share, 2025 |
  | Salt Lake City | 41620 | 4 | 1.22% | 4 | yes | fails: monitors, 2025 |
  | Los Angeles | 31080 | 1 | 1.50% | 1 | yes | fails: monitors, 2025 |
  | **Phoenix** | 38060 | **10** | 0.57% | **10** | yes | **passes** |

- **What limited the others (descriptive only; no rule was changed):** few sites have ≥ 8 good
  years of *hourly* 88101 data. Many hourly regulatory instruments in Chicago, Salt Lake City and
  Los Angeles began reporting in 2016 or later. Phoenix's went hourly in 2010–2012.
- **Consequences:**
  - The issue time stays 06:00 America/Chicago (D-019, frozen; see its Status).
  - Training labels come from Phoenix's 10 qualifying monitors (AQS site IDs): 040130019,
    040131003, 040131004, 040132001, 040134003, 040134005, 040139812, 040139997, 040210001,
    040213015. That's eight in Maricopa County (013) and two in Pinal County (021).
  - The public page credits the Arizona and Maricopa County agencies (D-025).
- **Alternatives:** none. The choice rule was fixed in advance. Chicago, the default, would have
  won only if it passed.
- **Status:** Active.

---

## D-031 · 2026-11-19 · Raw data is stored as received; out-of-range readings are counted, not blocked

- **Decision:**
  - Downloads (`raw/`) keep every reading as received.
  - `validate_hourly` blocks only on *structural* problems: columns, types, UTC times, site
    IDs, and "available after measured".
  - Readings outside a crude, unsourced range (−10 to 1,000 µg/m³) are **counted**, in each
    part's manifest entry and its log line, and never dropped or blocked at ingestion.
  - T12 sets sourced bounds and decides how such hours are treated.
- **Why:** The first bulk run stopped on 1,167 µg/m³ at site 040130019, at 07:00 UTC on
  2014-01-01. That's midnight in Phoenix on New Year's, almost certainly fireworks. It's a real
  event, and my guessed 1,000 limit would have blocked it.
  - Judging data belongs downstream of a faithful raw copy, so every quality decision is
    visible and repeatable.
  - This fixes the check's cause (a guessed bound in the wrong place). It doesn't loosen it:
    the count is still reported, and T12 still decides.
- **Alternatives (rejected):**
  - Raise the bound and keep blocking: still a guess, and the next real extreme stops the run.
  - Drop out-of-range hours at download: loses real events from the raw copy permanently.
- **Status:** Active. Owner's choice, 2026-11-19. The sourced per-method bounds are in D-032;
  how out-of-range hours are treated is settled in D-033 (excluded and counted).

---

## D-032 · 2026-11-19 · Labels and live inputs come from the same kind of instrument (settles OQ-8)

- **Decision:**
  - Training labels are built from AQS **hourly** `sampleData` (parameter 88101, sample
    duration 1 hour), averaged into daily means by our own rule: POCs per hour first, then
    ≥ 18 of 24 hours of the city's local day.
  - AQS's own daily summary records (and their sample-duration and pollutant-standard
    variants) are **not used for labels**, so OQ-8's question about which daily records count
    doesn't arise.
- **Checked against AQS's method table** (`methods_all.html`, parameter 88101, 2026-11-19).
  The training sites' hourly instruments use four methods, all **Continuous** and **FEM**:
  - 170: Met One BAM-1020 (EQPM-0308-170);
  - 181: Thermo TEOM 1400/1405 FDMS (EQPM-0609-181);
  - 182: Thermo TEOM 1405-DF FDMS (EQPM-0609-182);
  - 638: Teledyne T640X (EQPM-0516-238).
  - AirNow reports continuous monitors, and the same sites (`AQSID` = AQS site ID). So labels
    and live inputs measure the same thing.
  - The codes and their AQS valid ranges are in `observations/sites.py`.
  - `unverified_methods` flags any other code before training. A new instrument type is
    checked, never assumed.
- **For T12 (D-031):** AQS's per-method valid ranges are the *sourced* bounds:
  - 170: −10 to 975;
  - 181 and 182: −10 to 5,000;
  - 638: 0 to 10,000.
  - The 2014 fireworks hour (1,167) came from method 181, so it's inside its instrument's range.
- **Status:** Active.

---

## D-033 · 2026-11-19 · Validation rules for the skeleton (T12a)

- **Decision:** what each rule does, set before any real data was checked:

  | Class | Rule | Severity | Effect on the rows |
  | --- | --- | --- | --- |
  | Duplicates | the same (source, site, POC, hour) twice | hard | run stops |
  | Implausible values | a method with no sourced range (D-032) | hard | run stops; excluded |
  | Implausible values | outside the method's AQS valid range | warn | **excluded and counted** |
  | Implausible values | negative but inside the range | info | kept (instrument noise) |
  | Implausible values | 12+ identical hourly values in a row, one instrument | warn | kept |
  | Coverage gaps | a local site-month with < 75% of its hours usable | warn | none |
  | Coverage gaps | a listed site with no rows at all | warn | none |
  | AirNow IDs | the reader's drop counts (not an AQS ID, unmatched site, other) | info | none |

  - **Hard** stops the run: the daily flow writes no record (T6 wires this).
  - **Warn** is reported and the run goes on. **Info** is counted for the record.
  - AirNow rows carry no method, so they get the widest verified range (−10 to 10,000).
  - Coverage is judged on usable hours, with co-located instruments counted once per hour.
    History starts each site at its first reading and covers the final years only (2009 to
    the start of the current year). The daily flow expects the whole day.
  - Reports hold counts, sites and times, never a measurement. So a report covering 2025 says
    nothing about the test period's values (D-008).
- **Why:**
  - **Out-of-range hours are excluded (owner's choice):** AQS says the instrument can't
    measure outside its range, so such a reading is a fault. One faulty hour shouldn't stop the
    day, but it shouldn't skew the average either. The raw copy keeps it (D-031).
  - **The flat-line rule is a judgement (owner's choice):** no published EPA threshold was
    found. Half a day of identical values is very unusual, and warn-only makes a false alarm
    free. T12b can tighten it.
  - **75%** is the SPEC's daily rule (18 of 24 hours), applied per month.
  - **Duplicates are hard** because a repeated hour means a pipeline or source fault, and it
    would silently double-weight that hour in a daily mean.
- **Alternatives (rejected by the owner):**
  - out-of-range hours: keep them and only warn, or block the run;
  - flat lines: 6+ hours, or 24+ hours with exclusion.
- **Status:** Active. Owner's choices, 2026-11-19. Refines D-021 and settles D-031's "how such
  hours are treated". *Refined 2026-11-24 (D-054):* AirNow hours are judged against their own
  site's instrument, no longer the widest range.

---

## D-034 · 2026-11-19 · The daily forecast's record and its edge cases (T6)

- **Decision:** set before any real run, by the owner:
  1. **The record is named after the target day:** `records/forecast_date=<D+1>/forecast.json`.
     Scoring (T10), the page (T7) and the AQS re-score (T26) look up a day directly; the issue
     date is stored inside.
  2. **A monitor without a valid D−1** (under 18 of 24 hours) is left out and listed in the
     record with its hour count. **No qualifying monitor:** the run fails with no record, so a
     retry can succeed once AirNow's files arrive.
  3. **Fail loudly until T9:** every failure raises and the command exits 1. Prefect (T8) marks
     the run failed, and T9 adds the email alert.
  4. **Strict issue-time cut:** only AirNow rows published by the issue time are used. Later
     rows are dropped and counted (`dropped_published_after_issue`).
- **Measured on 2026-11-19:** AirNow **rewrites each hourly file for about 7.7 hours** after its
  hour. Every file of 2026-11-17 and 2026-11-18 was last modified 6.7–7.7 hours after it. The
  "about three hours" seen in T5 was only a first version.
  - An on-time run (06:00 Chicago = 12:00 UTC in winter) sees every file as it stood then.
  - A run after about 13:42 UTC drops D−1's last two hours (22 of 24 left, still valid).
- **S3 behaviour relied on** (AWS user guide "conditional writes" and the PutObject API
  reference, read 2026-11-19):
  - `If-None-Match: *` writes only if the key has no current version, otherwise **412**;
  - of racing writes, "the first write operation to finish succeeds";
  - **409** means a delete raced the write, and the docs say to retry (we retry 3 times);
  - on a versioned bucket a delete reopens the key, so the pipeline has no delete permission
    (`infra/iam.tf`) and no lifecycle rule expires a current record (`infra/s3.tf`);
  - a lost reply after a successful write would look like a 412 on retry. So on 412 the stored
    record is read back and used, and the published forecast is always the recorded one.
  - moto 5.2.5 enforces the 412 and the delete-reopens behaviour (checked 2026-11-19).
- **Order of a run:** check the issue time → reuse an existing record (never recompute) →
  fetch → drop late rows → validate, saving the report → stop on a hard failure → forecast →
  **record (once)** → publish `latest.json`. That file is never rewritten with the same content
  and never moved to an older day.
- **Why:**
  - (1) avoids a "+1 day" in every reader;
  - (2) keeps nine monitors' forecasts when one is down, and never hides the gap;
  - (3) builds alerting once, in T9;
  - (4) keeps the live track record, our truly unseen test, free of after-the-fact data.
- **Alternatives (rejected by the owner):** (1) issue date; (2) any thin monitor stops the run,
  or fall back to an older day (that would change D-009's persistence); (3) build the email
  now; (4) use the latest files and flag the record.
- **Status:** Active. Owner's choices, 2026-11-19. Refines D-019 (the AirNow timing) and D-009
  (persistence on a thin day). (4)'s "published by the issue time" is refined by D-064: published
  strictly before it.

---

## D-035 · 2026-11-19 · Tests run in parallel to keep the core suite under 30 s

- **Decision:** pytest-xdist 3.8.0 (looked up on PyPI) runs the core suite on **4 workers with
  `--dist load`** (`pyproject.toml` addopts). `-n 0` runs serially, e.g. when debugging.
- **Why:** T6's leakage property tests run the whole forecast on every example, and pandas'
  fixed cost per call makes each run about 20 ms. The suite went from about 24 s to 34 s, over
  the SPEC's 30 s.
  - Profiling found no single hotspot to fix.
  - Removing repeated work (a cached baseline, one moto per file) wasn't enough.
  - Measured: serial 33 s; 4 workers with `load` 15 s; 6 or 8 workers 19–20 s; 12 (`auto`)
    24 s, because starting workers costs more than it saves.
- **Alternatives (rejected by the owner):** fewer property examples in the everyday run (it
  checks less); a separate CI step for these tests (locally they'd only run on request).
- **Status:** Active. Owner's choice, 2026-11-19. Refined by D-046 (2026-11-22): the suite's
  creep fixed, 4 workers re-measured, and CI's 75 s limit.
  *Refined 2026-11-24 (D-057):* the goal is the median of three quiet runs; tests
  distribute by group.
  *2026-12-01 (T17):* the groups have never applied (pytest 9 with xdist 3.8.0), so tests
  distribute singly, as with `load`; the fix is #160.
  *2026-12-02 (D-069):* groups stay; they apply once an xdist release carries upstream's fix.
  *Refined 2026-12-02 (D-071):* a worker per logical CPU (`-n auto`); the goal is 35 s.
  *Refined 2026-12-05 (D-079):* the goal is 43 s.

---

## D-036 · 2026-11-19 · The public page: AQI rules, public files, credits and the go-live gate (T7)

- **AQI, from EPA's Technical Assistance Document** (EPA-403/B-26-003, May 2026, read
  2026-11-19), in one home, `airwatch/aqi.py`:
  - PM2.5 truncated to 1 decimal; Equation 1 on Table 6's 24-hour breakpoints; the index rounded
    to the nearest integer (p. 13–14);
  - above AQI 500, Equation 1 extends the 301–500 segment (Table 6, footnote 4);
  - **the area's value is the highest monitor** (p. 13: "the highest concentration among all of
    the monitors within each reporting area");
  - the categories and **standard colours** from Tables 1–2. ColorVision Assist colours are
    optional and not used.
  - **Not in the TAD:** a negative mean reads as AQI 0, and the text on each colour is black or
    white, whichever has the higher WCAG contrast.
- **The colours have one home:** `aqi.py`, sent in the JSON. The site holds none (a test checks
  this). This refines D-025's "pinned in one place in `site/`" to one place overall.
- **Public files** (`publish.py`, version 2):
  - `latest.json` has the city summary and every monitor;
  - `history.json` holds every recorded day, newest first, **rebuilt from the private records**
    on each run, so it can't drift from them.
  - Each payload must pass a strict JSON schema (`forecast/schemas/`, no field outside the list)
    and a secret scan before upload; a refusal writes nothing.
- **The page:** plain HTML, CSS and JavaScript, with no outside scripts or styles.
  - A Content-Security-Policy allows only the page itself and the public bucket.
  - Data is written as text, never as HTML.
  - A local `?data=` preview accepts same-site paths only (a test found that `//host/` slipped
    through the first rule).
  - No chart library yet: charts are T25, which pins its version.
- **Checks on the page's code:** Biome 2.6.8 (`biomejs/pre-commit`, pinned to the release
  commit, published 2026-11-15) lints and formats the JavaScript and CSS. `node --test` runs the
  page's tests in CI, with Node from `.nvmrc`. The lint-coverage test now also requires every
  JS and CSS file to be in Biome's scope.
- **Go-live gate (owner's choice):** `.github/workflows/pages.yml` packages only `index.html`,
  `app.js` and `style.css`. Its deploy job runs only when the repository variable
  `PAGES_GO_LIVE` is `true`. The owner sets it after emailing the signed AirNow guidelines form
  (D-025) and waiting for any reply.
- **Credits (owner's choice, against the agent's recommendation):** every planned source from
  the first page, each with what it's used for:
  - EPA AirNow (the forecasts shown);
  - EPA AQS (validated history, training);
  - Open-Meteo, CC BY 4.0 (weather, being added);
  - Copernicus CAMS (composition forecasts, being added).

  The agencies (Maricopa County AQD, Arizona DEQ, Pinal County AQCD, from AirNow's
  `DataSource` field) and EPA AirNow come first, as D-025 requires.
- **Why:** EPA's rules are the data provider's terms (D-025), so they're taken from the document
  and pinned by tests to its own worked example. The gate keeps a public repo's Pages site from
  going live before the form. The schema and scan stop a future bug from publishing private
  data.
- **Alternatives:**
  - deploy normally once the form is sent, or leave the deploy job out (owner chose the gate);
  - credit only the sources in use (the agent's recommendation; the owner chose all);
  - the median monitor as the city value (rejected: the TAD says the highest).
- **Design review (frontend-design plugin; owner chose "fixes and scale band", system font),
  same night, before the PR:**
  - **Fixes:**
    - the heading names the forecast day ("Forecast for …"), never "Tomorrow", which goes
      wrong once that day has started;
    - the page's own palette is neutral and cool, with no colour that could pass for an AQI
      category (a test checks every colour in `style.css`);
    - the history uses the category colours;
    - links show a visible keyboard focus;
    - the load error says what happened and what to do.
  - **The scale band is the hero:** the six categories as equal segments, with a marker placed
    within the forecast's category. `latest.json` carries the category table from
    `aqi_scale()`, so the colours still have one home.
  - **Monitors are listed by concentration, highest first.** That's the rule that picks the
    city summary, because two monitors can share an AQI. Each monitor has a CSS bar, hidden on
    narrow screens where it repeats the number.
  - **Type:** a 1.25 modular scale on the system font. Self-hosting a typeface was declined.
  - **Checked by screenshot** in headless Edge at desktop width and in a 360 px frame. A
    plain 390 px window looked clipped only because headless Edge has a minimum window width.
- **Status:** Active. Owner's choices, 2026-11-19. Refines D-025 (where the colours live).
  *Refined 2026-12-10 (D-097):* T25 uses no chart library; its map and charts are the page's
  own SVG, and the CSP is unchanged.
  *2026-11-20:* the go-live gate is met (D-039). *2026-12-08 (#224):* `latest.json` also
  names the forecaster that issued the day (`forecaster`, from `evaluation/names.py`; the
  schema pins each `method` to its words; still version 2), and the page's method paragraph
  is built from it.
  *Refined 2026-12-10 (D-098):* the screenshots by hand are now CI's, in headless Chromium
  at 360, 320 and 1280 px, with axe-core's WCAG AA scan.
  *Refined 2026-12-10 (D-099):* the category badges and the number columns' headers wrap at
  every width, not only under 32rem, so no table scrolls inside its box on a desktop.

---

## D-037 · 2026-11-20 · Code comments are banned, held by a ratchet (#55)

- **Decision:** code says what it does through names, types, test ids and assert messages.
  Whatever a comment would add beyond that goes where it belongs:
  - a decision goes to a D-entry in this file;
  - a test's scenario goes into its docstring;
  - a hacky spot gets an issue to fix the code.
- **Scope (owner, 2026-11-20):** Python `#` comments in `src/`, `scripts/` and `tests/`; JS and
  CSS comments in `site/` and `tests/site/`.
  - Not counted: Python docstrings, and JSDoc blocks directly before a declaration (the JS
    equivalent).
  - Not counted: tool pragmas (`# type: ignore`, `# noqa`, `# pragma: no cover`, `# fmt:`,
    `# ruff:`, `# mypy:`). A pragma followed by prose still counts.
  - Not counted: config files (workflows, Terraform, `pyproject.toml`, pre-commit). Their
    comments carry the version tag after each pinned SHA and the reason for each lint ignore,
    which other rules require.
- **Enforcement:** `airwatch.devtools.comments`, run as a pre-commit hook (so also in CI's
  pre-commit step) and as a core test.
  - It counts comments per file against `comment-baseline.json`. A file may never go over its
    allowance, and a file not listed may have none.
  - When comments are deleted, the baseline must be lowered to match (`--update`). `--update`
    refuses to raise any allowance, so the baseline only ever goes down.
  - A test checks that every folder holding code is in the scope, so a new folder can't slip
    past it.
- **Why:** comments drift from the code they describe. Some also excuse a hack that then gets
  copied. Decisions in a comment are invisible to anyone reading this log. Ruff has no rule
  that bans comments (its `ERA` only catches commented-out code), so the check is our own.
- **Where the checker lives:** in the package (`src/airwatch/devtools/`), so strict mypy and
  the coverage floor apply to it, like the rest of the core logic.
- **The process:** `/delete-comment` (`.claude/skills/delete-comment/`) sorts comments into
  Tautology, Stale, Excuse and Decision record, then acts on each kind. The first pass's list
  is kept in `notes/comment-audit-2026-11-20.tsv`, and the facts it moved out of the code are
  in D-038.
- **Status:** Active. Owner's request and choices, 2026-11-20.

---

## D-038 · 2026-11-20 · Code notes: the decisions that lived in comments (#55)

- **Decision:** these choices and facts came out of code comments in the D-037 audit. No other
  entry held them. Each names where it applies. Comments that only pointed to an existing entry
  were deleted, since that entry stays the fact's home (the full list is in
  `notes/comment-audit-2026-11-20.tsv`).
- **AQS API** (`scripts/aqs_bulk.py`, `scripts/city_check.py`, `AQS_PAUSE_S = 6.0`):
  - AQS's terms ask for at most 10 requests a minute and a 5-second pause between requests
    ("Request Limits and Terms of Service", `aqs.epa.gov/aqsweb/documents/data_api.html`, page
    dated 2020-01-10, read 2026-11-20). A violation may get the account disabled without
    notice. Six seconds keeps under both limits.
- **AQS data** (`airwatch.observations`):
  - An AQS site ID is 9 digits: state (2), county (3), site (4). AirNow's `AQSID` uses the
    same form for monitors that are in AQS.
  - AQS's `time_local` is local *standard* time all year, with no DST. Only the GMT fields are
    read.
  - An AQS row's `available_at_utc` is the end of its `date_of_last_change` day. That's the
    earliest moment AQS is known to have held the value, which is what the leakage rule needs.
  - `time_utc` in the hourly schema is the start of the hour.
  - The bulk download writes a part's data first and only then the manifest entry that marks
    it done. A failed data write leaves the part to fetch again, never listed as done with no
    data behind it.
- **AirNow** (`airwatch.observations.airnow`):
  - About 30% of live PM2.5 rows carry 12-character or lettered IDs: temporary, tribal or
    international monitors. They can never map to an AQS site, so they're counted, not fatal.
- **Logging:** `scripts/aqs_bulk.py` and `airwatch.validation.report` set `botocore`, `boto3` and
  `urllib3` to ERROR. The SDK otherwise logs its own retries and token refreshes with
  tracebacks, and our rule is that request details are never logged. #52 gathers this into one
  logging setup. (httpx's request logging is handled by `fetch_json`, whose docstring says how.)
- **Time** (`airwatch.timeutil` and its property tests):
  - `ISSUE_TZ` and `ISSUE_HOUR_LOCAL` are module constants, deliberately not settings. Changing
    them changes every result, and D-019 is frozen.
  - `datetime` is a subclass of `date`, so a function that takes a calendar day rejects a
    `datetime` explicitly. Passing one is almost always a bug about which day is meant.
  - The DST reference in the tests follows US law since 2007 (Energy Policy Act of 2005): DST
    starts the second Sunday in March and ends the first Sunday in November, both at 02:00.
  - Hypothesis's `datetimes()` takes naive bounds, and `timezones=` decides whether examples are
    aware. That's why the bounds carry `# noqa: DTZ001`.
  - Instants in different zones are compared as POSIX timestamps. PEP 495 makes `==` False
    across zones for a time in the fold, the repeated hour when DST ends.
- **Validation** (`airwatch.validation`):
  - A missing value is never inside an instrument's valid range, so it's excluded.
  - The Markdown report shows the first 20 items per rule; the JSON keeps every item.
  - The last group of tests in `test_checks.py` came from planting bugs in the checks, as
    tests of the tests.
- **The page** (`site/`):
  - `?data=` accepts a same-site path only: `./x` or `/x`, named segments, no `..`, and never
    `//`, because to a browser `//host/` is another site.
  - On narrow screens the monitor bar is hidden, because it repeats the AQI number. Its room
    goes to the category name.
- **Tests:**
  - Secret-shaped test strings are built in pieces (`"AKIA" + "…"`), so secret scanners don't
    flag the test file itself.
  - PyYAML follows YAML 1.1, where a bare `on` key loads as the boolean `True`. The workflow
    tests read both keys.
  - The 2025 property test in `test_city_check.py` runs 20 Hypothesis examples. Each one
    re-scores about 15,000 history rows, and the property is that 2025 values are never read
    at all, not a hunt for rare edge cases. This predates D-035, where the owner declined fewer
    property examples in general. It stays as it was and is recorded here.
- **Status:** Active. Recorded from the code, 2026-11-20 (#55).

---

## D-039 · 2026-11-20 · AirNow's reply: the go-live gate is met (#14)

- **Decision:** the page may go public with the D-025 credits and labels as built. The owner
  emailed the signed Data Use Guidelines form to `dmc@airnowtech.org` (D-025, obligation 6),
  and AirNow replied.
- **The reply, as the owner summarised it (2026-11-20):**
  - AirNow data is U.S. government public-domain information.
  - Emailing beforehand is an administrative courtesy, so AirNow can track outside
    integrations and share data-handling advice. It is not a licence step, and it doesn't
    block a non-commercial student or portfolio project.
  - They may follow up in a couple of weeks, or may not.
- **Still open:** the email also asked whether AirNow tells the three reporting agencies, or
  whether the owner should. The reply as summarised doesn't answer that. The page already
  credits the agencies first (D-025, obligation 3). If AirNow's follow-up asks for more, it
  gets a new D-entry.
- **Why:** D-036's gate was "after emailing the form and waiting for any reply". The reply
  came, and it says the email was never a blocker.
- **Status:** Active. Owner's decision, 2026-11-20. Meets the gate in D-036 and obligation 6
  in D-025.

---

## D-040 · 2026-11-20 · The Prefect daily deployment (T8, #15)

- **AWS access: keyless** (settles D-024). Prefect Cloud is an OIDC identity provider, and a
  managed run can assume an AWS role through `AssumeRoleWithWebIdentity`. Prefect then injects
  temporary credentials ("Federated Identity" on the work pool; Prefect's guide
  `managed-aws-federated-identity`, read 2026-11-20).
  - `infra/prefect.tf` adds the OIDC provider and the role `pm25-forecast-prefect-run`, with
    only the T3b pipeline policy and sessions of up to 1 hour.
  - The trust is `StringEquals` on the `prefect-cloud` audience and `prefect:account:<our
    account ID>`. Prefect's token names the account, not a workspace or deployment, so any run
    in our account could assume the role. The account holds only this project.
- **No secrets in the run at all.** AirNow's hourly files are public, and the AWS credentials
  are injected. The AirNow API key and the AQS email and key are now optional settings:
  `Settings.aqs_credentials()` fails clearly in the two scripts that need them. A Secret block
  was rejected as unneeded. Templating one into `job_variables` was also ruled out, because the
  value would be resolved at deploy time and stored with the deployment.
- **Code and dependencies** (owner's choice: lock-exact):
  - Each run clones `main` from the public repo. Prefect documents no way to pin a commit, and
    `main` changes only through CI-gated PRs.
  - It installs `requirements/prefect-run.txt`, exported from `uv.lock` with hashes, then our
    package with `--no-deps`. A test fails if the file drifts from the lock, and the weekly
    lock job regenerates it in the same commit.
  - The image is pinned to `prefecthq/prefect:3-python3.12` (D-026).
- **Dry run unless scheduled:** the flow defaults to `publish=False`. Only the 06:00
  America/Chicago schedule passes `publish: true` (D-019), so a manual run from the UI or CLI
  writes no record and no public file.
- **Thin flow:** `airwatch.flows.daily` reads the settings and its run ID and scheduled start,
  then calls `airwatch.forecast.job.daily_job`. The job and every rule it relies on are tested
  without Prefect. The flow has no retries, because a failed day is the watchdog's to handle
  (D-011).
- **Compute minutes** (owner's choice: a ledger now, email in T9):
  - Prefect bills from container start-up to teardown, rounded up, and documents no usage API.
  - Each run files its estimate once, under its run ID, in
    `reports/compute/month=YYYY-MM/` (UTC months). The estimate runs from the scheduled start
    to the end of the run, rounded up, plus 1 minute of teardown.
  - The month's total is logged, with a warning above 300 of the free 500 minutes. A dry run is
    counted too, since it uses the same minutes. The ledger is written even when the forecast
    fails.
  - The email at 300 moves to T9, which builds the SNS path anyway. Until then, the estimate is
    checked against Prefect's usage page by hand.
- **Deployments used:** 1 of the Hobby plan's 5 (a test caps `prefect.yaml` at 5).
- **Status:** Active. Owner's choices, 2026-11-20. The first deploy is the owner's
  (`notes/guides/T8-PREFECT.md`, D-023). *2026-11-20 (#63):* runs time out after 30 minutes
  (owner's choice), because the managed pool's default is 24 hours. *2026-11-20, first deploy
  (#15):*
  - Deployment `daily-forecast/daily-forecast` created. The AWS role was applied, and the pool's
    Federated Identity set.
  - Two manual dry runs completed. The second (`rose-ocelot`, `target_day=2026-11-19`) fetched
    AirNow on Prefect's machines and forecast 9 monitors. It wrote a ledger entry and no record
    or public file.
  - The managed pool's default image is `prefecthq/prefect-client:3-latest`, so the D-026 pin is
    what keeps the run on Python 3.12.
  - Two first-run fixes: install our package from inside the clone (#66), and set the `airwatch`
    logger to INFO so its lines reach Prefect (#68).
  - *Correction:* "Prefect documents no way to pin a commit" is wrong. Prefect 3.9.4's
    `git_clone` step accepts `commit_sha`. Runs still clone `main`, because the reason above
    (`main` changes only through CI-gated PRs) still holds.
  - *2026-11-20 (T9, D-041):* the email at 300 minutes is built: the watchdog sends it once a
    month.
  - *2026-11-21, the first scheduled run:* `jade-seahorse`, scheduled for 06:00 Chicago
    (12:00 UTC) with `publish: true`, Completed.
    - It recorded 2026-11-22 for 10 monitors, all with a valid day, then published
      `latest.json` and `history.json` in the same second, after the record.
    - The page shows AQI 54, Moderate. About 3 minutes; 12 of 500 this month.
    - No manual action (Checkpoint B).
  - *2026-12-07 (#212, D-084):* the export gains `--emit-index-url`, so the run installs torch's
    CPU wheel (torch and scikit-learn are now the package's own dependencies); about 42 s more a
    run, timed on Managed.

---

## D-041 · 2026-11-20 · The watchdog (T9, #16)

- **Shape** (refines D-011): EventBridge Scheduler invokes one Lambda twice a day, in
  America/Chicago time (08:00 and 09:00 exist every day; DST changes happen at 02:00).
  - **08:00, retry:** no record for the target day (D+1, D-034) → start the deployment through
    the Prefect API, with `publish: true`, the explicit `target_day`, and the idempotency key
    `watchdog-<day>`, then email. A repeated call returns the same run (HTTP 200, per Prefect's
    server code). A failed start emails and fails.
  - **09:00, verify** (owner's choice): the record still missing → email. It starts nothing and
    never reads the key.
  - **Drill** (`"drill": true` in a hand-made test event):
    - it uses its own idempotency key, `watchdog-drill-<day>`, so a test never uses up a real
      day's key, and its emails say DRILL;
    - a drill retry must target a day whose 06:00 issue time hasn't come. The run it starts then
      stops as too early, before writing anything, so a drill can't publish.
  - "Done" is the S3 record, checked by listing the exact key (D-011).
  - A late retry is safe: `run_daily` accepts any time after 06:00, uses only AirNow rows
    published by 06:00, and reuses an existing record (D-034).
- **Compute-minutes email** (moved from T8, D-040; owner's choice: once a month): at 08:00 the
  Lambda sums the month's ledger the same way `record_run` does. Over 300 of the free 500, it
  creates `reports/compute-alerts/month=YYYY-MM/over-300.json` only if absent, then emails.
  - The marker sits outside the ledger folder, because `record_run` sums every file in that
    folder.
  - Record first, then email (owner's global rule). If the email then fails, the run fails, and
    the error alarm below emails instead.
- **Fails closed:**
  - every error emails its kind (an AWS error code or an exception type, never the text) and is
    re-raised;
  - a CloudWatch alarm on the Lambda's `Errors` (which counts timeouts) emails through the same
    topic;
  - Lambda's own async retries are off, because a failed check has already emailed; the
    scheduler retries a failed invoke twice, within an hour.
  - Known gap: if the scheduler itself stopped invoking, nothing would email. The page's date
    shows it.
- **Credentials:**
  - Hobby has no service accounts (Prefect's pricing page and service-account docs, read
    2026-11-20). So the key is a dedicated user API key, `pm25-forecast-watchdog`, with an
    expiry date (TOKENS.md).
  - It's a SecureString at `/pm25-forecast/prefect-api-key`, created by the owner outside
    Terraform, so its value is never in Terraform's state. The role may read that one parameter.
    The `aws/ssm` key already lets every principal in the account decrypt (SSM docs), so no KMS
    grant is added.
  - **The SDK's loggers are pinned at WARNING.** At DEBUG, botocore logs response bodies, and a
    test showed the SSM reply's key in them. The Lambda logs at INFO.
- **Least privilege:**
  - the Lambda: list `records/` and `reports/compute/`, read the ledger, create the alert
    marker, read the one parameter, publish to the one topic, write its own logs;
  - the scheduler role: invoke this Lambda only, trusted only for this account;
  - no deletes, no wildcard resources (Terraform tests, with planted bugs caught).
- **Packaging:**
  - `src/airwatch/watchdog/handler.py` imports only the standard library and boto3 (a test
    checks), because `airwatch/__init__.py` needs the installed package's metadata.
  - Its record key, ledger rules and target day are tested equal to the forecast's. The target
    day is checked by a property test across 2026–2040, DST days included.
  - `python -m airwatch.watchdog.build` zips it as `handler.py`, plus boto3 and tzdata from
    `requirements/watchdog.txt` (a `watchdog` dependency group, exported with hashes, checked
    for drift, and regenerated by the weekly lock job). The wheels are for Linux arm64 and
    Python 3.12.
  - AWS recommends shipping the SDK (Lambda runtimes page). AWS doesn't document whether the
    image has time-zone files, so tzdata is bundled.
  - The zip is reproducible: two real builds give the same SHA-256, so `plan` shows no change
    until the code or lock does.
- **Runtime:** `python3.12` on arm64 (D-026), with 128 MB and a 60 s timeout. Deprecation:
  2028-10-31 (Lambda runtimes page, read 2026-11-20).
- **Cost** (AWS pricing pages, read 2026-11-20):
  - Lambda: 1M requests free a month.
  - EventBridge Scheduler: 14M invocations free.
  - SSM standard parameters: free.
  - SNS: 1,000 email notifications free.
  - CloudWatch: 10 alarm metrics and 5 GB of logs free.
  - About 60 invocations a month: $0.
- **Alternatives:**
  - Wait in the Lambda for the retry's record: up to 15 minutes billed, and a false alarm if
    Prefect starts slowly.
  - Email only when the start fails: a retry that starts and then fails would go unnoticed.
  - Email every day over 300: up to about 30 emails a month.
  - Terraform-managed SSM value: the key would sit in state.
  - Rely on the runtime's boto3 and time-zone files: against AWS's advice, and unversioned.
- **Status:** Active. Owner's choices, 2026-11-20. The first plan, apply and drill are the
  owner's (`notes/guides/T9-WATCHDOG.md`, D-023). *2026-11-20, set up and drilled (#16):*
  - Plan: 13 to add; applied. A second plan showed no changes. The email subscription is
    confirmed.
  - Four drill invokes, all as designed:
    - verify for 11-21 (record present): no email;
    - verify for 11-22 (missing): the DRILL email;
    - retry for 11-22: one Prefect run, `fragrant-turaco` (`publish: true`, key
      `watchdog-drill-2026-11-22`). It failed with `TooEarlyError` and wrote only a ledger
      entry (3 min);
    - the same retry again: `already started` and still one run. That confirms on Prefect
      Cloud the idempotency behaviour read in the server code.
  - The watchdog's logs: 4 INFO lines, with no key-shaped string and no `Bearer`.
  - The zip no longer carries uv's empty `.lock` file (#73). That changes the zip's hash
    once, so the next plan updates the Lambda's code.
  - *2026-11-21, the first real checks failed* (08:00 and 09:00, both emailed, and the
    error alarm fired; nothing else was affected, and the forecast was recorded at 06:01):
    - **The cause:** `jsonencode` in `infra/watchdog.tf` wrote the placeholder's `<` and
      `>` as `\u003c` and `\u003e`. The scheduler substitutes only the literal
      `<aws.scheduler.scheduled-time>`, so the Lambda got the placeholder itself.
    - **Why the checks missed it:** the Terraform test compared the input after
      `jsondecode`, which turns the escapes back into `<` and `>`. The drill invoked the
      Lambda directly, so it never went through the scheduler.
    - **The fix:** the input is plain text. A Terraform test now checks the raw string for
      the literal placeholder (it failed on the old code), and the guide reads each
      schedule's stored input after apply. The error email now names the value it got
      (at most 60 characters; it holds no secret).
    - *Applied 2026-11-21 (0 added, 3 changed)*. Both stored inputs read back with literal
      `<` and `>`. A one-time schedule (13:45 Chicago, deleted after completion) then ran a
      drill verify through the real scheduler. It logged `target_day 2026-11-22, record
      present` (so a real time was substituted), sent no email, and deleted itself. The
      guide now has this test as step 7b.
  *Refined 2026-11-24 (D-058):* the watchdog starts the weekly lock run on Mondays.
  *2026-12-03 UTC (#174):* the zip is the same from any folder: each `*.dist-info/RECORD`
  lists only the files the zip ships. jmespath's left-out console script kept a hash that
  changed with the building interpreter's path. New hash `8a32d6ba…`; in force once the
  owner applies it.
  *Refined 2026-12-09 UTC (D-089, #235):* at both checks it relays the pipeline's flag files
  (an email, and a GitHub issue for a drift or retrain flag), and on Mondays at 09:00 it emails
  if the weekly drift summary is missing.

---

## D-042 · 2026-11-20 · Daily scoring (T10, #17)

- **When** (owner's choice): day T is scored by the run on the **morning of T+2** (from 06:00
  Chicago), from a **fresh download** of all of T's AirNow hours.
  - AirNow rewrites each hourly file for about 7.7 hours (D-034). At 06:00 on T+1, T's last hours
    aren't final, and the forecast's strict cut drops them (20 Nov's record used 22 of 24 hours).
  - By the T+2 morning every file for T has settled, so the score is complete, final for AirNow,
    and the same whenever the run happens (a watchdog retry gives the same answer).
  - `score_day` refuses a day before that moment.
- **Actual:** each monitor's mean over the local day with the forecast's own rule. The new
  `day_means` in `forecast/run.py` is now the one home of the 18-hour rule for forecast and score.
  The same validation runs first. A hard failure leaves the day unscored, for a later run.
- **Score:**
  - per monitor: forecast minus actual (positive means the forecast was too high), and its
    absolute value;
  - for the city: the mean absolute error (MAE) and the mean error (bias) over the scored
    monitors, from unrounded values;
  - a forecast monitor without a valid actual is left out of both and listed in `no_actual`, with
    its hours. A day with no valid actual at all is still a final score, with a null MAE.
- **Once per day:** create-only at `reports/scores/forecast_date=<T>/score.json` (inside the
  pipeline policy's `reports/`, so no IAM change), then reused. A racing writer's score wins. A dry
  run computes and writes nothing.
- **Catching up:** each run looks back 7 days, so a day missed by a failed run is scored later. A
  failing day doesn't stop the others; the failures are raised together at the end.
- **In the job:** scoring runs after the forecast is recorded and published, so it can never stop
  or undo that morning's forecast. `history.json` is rebuilt afterwards, even if a day failed, so
  the scored days still appear. A scoring failure fails the Prefect run; the watchdog stays quiet,
  because the record exists. The email for it comes with the flags (T24).
- **Public** (owner's choice: now, in `history.json`; D-012 already lists "recent actuals,
  scores"):
  - a scored day gains `score`: each monitor's actual (truncated to 1 decimal like the forecast,
    with its AQI and category) and error (2 decimals); the city's MAE and bias (2 decimals);
    `n_scored`; and the `no_actual` site IDs;
  - the history schema lists every field, so nothing extra can go public. The field is optional,
    so the page and `version` 2 are unchanged. The page draws it in T25;
  - errors come from the unrounded values, so a published error can differ by 0.1 from the
    published forecast minus the published actual.
- **Preliminary:** live scores are against AirNow. The AQS re-score follows (T26, D-004).
- **Checks:**
  - 534 Python tests, including 16 for scoring, the history and schema tests, and four
    integration runs on moto, with the forecast recorded on one morning and scored two days
    later;
  - 18 planted bugs caught (sign, MAE without abs, a day early, overwrite, dry-run write, the
    18-hour rule, the lookback, history not republished, and others).
- **Alternatives (rejected by the owner):** score on T+1 with the 06:00 view (usually 22 of 24
  hours); score on T+1 with the files at run time (the answer depends on the time of the run);
  keep the scores private until T25.
- **Status:** Active. Owner's choices, 2026-11-20. First real score: the 2026-11-22 run scores
  2026-11-20. *2026-12-08 (#233, D-087):* a failed scoring writes a note the watchdog emails, and
  the day's failure fails the run after its last step. *2026-12-12 (#32, D-104):* no AQS
  re-score follows; T26 is cut.

---

## D-043 · 2026-11-21 · The write-up's setup (T11, #18)

- **Docs tool:** Zensical **0.1.3** (PyPI, 2026-11-20), pinned with `==` in a separate `docs`
  dependency group, so the daily job's and the watchdog's requirements stay unchanged (D-040,
  D-041). Config in `zensical.toml`: `docs_dir = "docs"`, `site_dir = "site_build"` (the page's
  source owns `site/`), `strict = true`.
- **Numbers:** `results/results.json` is the one source. `airwatch.docs_macros` loads it as
  `results` through Zensical's native macros (`modules = ["airwatch.docs_macros"]`,
  `on_undefined = "strict"`, `on_error_fail = true`). A null shows as *(pending)*, with no
  filter needed, because a filter's `|` breaks a table row. The file holds the design counts
  from the frozen decisions (variants, baselines, folds) and nulls for every result. Writing it
  from the pipeline is a separate task.
- **Number check** (`airwatch.devtools.docs_check`, a pre-commit hook and a core test): any digit
  in `docs/` outside a macro's `results.…` path fails, code blocks, HTML comments and the rest of
  each macro included (so `{{ 4.2 }}` fails; found in the PR #84 review). Allowed literals: ISO
  dates, years 1900–2099, clock times (`06:00`, added when the first page needed the issue
  time), decision and task IDs, issue numbers, `PM2.5`, `PM10`, `D+1`, versions with a `v`,
  ordered-list markers, link targets. A macro naming a missing key fails too.
- **Length cap:** 400 words for the bottom line, 1,000 for any other page.
- **Vale 3.28.1** as a pre-commit hook (the upstream golang hook, pinned to the tag's commit), over
  `docs/`, the README and DEVELOPMENT.md. One project style, `styles/AirWatch/Banned.yml`, at
  `error` level. CI runs it in the pre-commit step.
- **Links:** Zensical's strict build already fails on broken links and anchors (checked
  2026-11-21 with a planted broken anchor), which settles D-016's open point. The separate checker
  D-016 asks for is **lychee 0.24.2** through `lycheeverse/lychee-action` 2.9.0, **offline**
  (`--offline --include-fragments`) over `site_build/` in a new CI `docs` job, so an outside site
  being slow can't fail a PR.
- **Dev commands:** one home, `DEVELOPMENT.md` at the root (owner's choice), linked from the
  README and imported by `CLAUDE.md` with `@DEVELOPMENT.md`. Not in `docs/`, so it isn't
  published or number-checked.
- **Scoped, not loosened (D-029):** two discovery tests (the comment ban's folder scope, Biome's
  file scope) walk the disk and found Zensical's bundled theme JS and CSS in the gitignored
  `site_build/`. That is generated output we don't own, so both skip exactly that folder. A test
  ties the skipped name to `site_dir`, so it can't drift.
- **Alternatives:**
  - Zensical in the `dev` group: rejected, since the docs build isn't needed for the core suite.
  - Vale in CI only, from a downloaded binary: rejected, because the hook gives the same version
    locally.
  - lychee checking outside links on every PR: rejected because it would be flaky. An outside-link
    check can come later as its own scheduled job.
- **Status:** Active. 2026-11-21. Refines D-016 (tool and versions; its open point settled) and
  D-022 (how its checks run).
  *2026-12-07 (#208):* the macros module also defines `model_name(key, form)`, which shows a
  forecaster by its prose or short name from `airwatch.evaluation.names` (a pending value stays
  *(pending)*, an unknown key fails the build), and the number check also fails a printed
  `results.….model` or `….forecaster` not wrapped in it. The owner chose two names per
  forecaster, that chart 1 (#80) labels its bars from the same map, and that the baselines'
  prose names take the index page's settled wording ("tomorrow like the last full day": the
  forecast is issued at 06:00, before the day is over), now printed there by `model_name`.

---

## D-044 · 2026-11-21 · The write-up's plan: pages, readers, charts, live record, publishing (#18)

Settled with the owner one question at a time, before any result was seen. The plan itself lives
in `notes/OUTLINE.md`, the writing rules in `notes/STYLE.md`.

- **Live numbers are a dated snapshot,** taken at the end of T29's 14-day window and quoted "as
  of" that date, with a link to the live page for today's numbers. *Why:* the prose is written
  once; a live number that keeps updating would move under it.
- **Counts written as words are banned in `docs/`** ("two" to "twelve"; Vale, error level). "One"
  stays allowed. *Why:* "six variants" dodged the digit check.
- **Four charts, declared now:** models against the baselines, error by month, the live forecast
  against what happened, and bad-air recall. Each is drawn **at build time** from a data file the
  pipeline writes into `results/`, and the images are never committed. *Why:* a chart saved by
  hand goes stale like a typed number, and declaring the charts before the results stops us from
  choosing only the flattering ones.
- **Seven pages:** a separate "How it runs" page for the engineering (record before publish, one
  record a day, the watchdog and its drill, tests, cost). *Why:* it is a main point for
  interviewers and was squeezed into half a page.
- **Two levels of reader:** the bottom line and the README in plain words for anyone; the
  chapters for a technical reader, with each term defined at first use.
- **Published at `/report/`** on the existing GitHub Pages site, by the same deploy. Built and
  dry-run early but switched off until T28's write-up is in, and switched on only at the owner's
  go. *Why:* the docs need a built site (raw Markdown shows the macros), and a half-empty
  report shouldn't be anyone's first impression.
- **The live record is compared with all three baselines,** so the daily job saves CAMS's D+1
  forecast each morning as issued. *Why:* SPEC criterion 4 asks for all three, and a CAMS
  forecast downloaded later may have been revised, which would be an unfair comparison. This is
  the one time-sensitive item: every day not saved is a day without a CAMS comparison.
- **The live record is split by forecaster:** the headline model is scored only on the days it
  issued (each record's `method`); the persistence launch period is shown apart. *Why:* pooling
  would mix persistence's days into the model's score.
- **The bottom line shows all three baselines,** not only persistence (SPEC criterion 4).
- **Alternatives (each offered, not chosen):** live numbers always current; number words left to
  review or warned only; charts saved by the pipeline or drawn in the browser; one live page for
  both topics; one reader level throughout; a separate docs host; publishing the skeleton now or
  page by page; live compared with persistence and climatology only; pooling the live days.
- **Status:** Active. Owner's choices, 2026-11-21. The build work is in its own issues.
  *Refined 2026-12-10 (#80, D-094):* how the charts are drawn at build time, and what they
  show before their results exist. *Refined 2026-12-10 (#82, D-096):* the report's switch,
  `REPORT_LIVE` in `pages.yml`, and the builder that puts the report under `report/`.
  *Refined 2026-12-10 (#31, D-097)* and *2026-12-12 (#31, D-103):* the page's live record:
  three baselines on common monitor-days, and its two charts (added here 2026-12-12; D-097's
  refinement had not been noted on this line).
  *Refined 2026-12-16 (#366, D-114):* the snapshot is as of 12-23, built after the 12-25 run
  scores that day; the model's days and the launch period in detail; one common set of rows.
  *Refined 2026-12-16 (#34, D-116, D-117):* eight pages, the eighth `docs/v1.md`; frozen
  sections are drafted before the freeze.

---

## D-045 · 2026-11-21 · How sure the result is: intervals and verdicts, reported only

- **Decision:** each comparison with a baseline, on the 2025 test year and on the live snapshot,
  reports the MAE gap (baseline MAE minus model MAE; positive means the model is better) with a
  **95% interval** from a **circular block bootstrap**:
  - blocks of 7 consecutive days, with every monitor on a resampled day kept together (nearby
    days and monitors share the same air);
  - 10,000 resamples, a fixed seed, and the percentile interval.
- **Verdict, fixed before any result:**
  - `better` if the whole interval is above zero;
  - `worse` if it is wholly below zero;
  - `no clear difference` otherwise.
  The pipeline writes the verdict into `results.json`, and the write-up quotes it. If the
  interval includes zero, the page says "no clear difference", whatever the point estimate.
- **Reported only:** the intervals and verdicts never affect model choice. D-010's selection
  rule, D-009's metrics and the one-time test read (D-008) are unchanged. The test-year
  intervals are computed in the same single run that reads the test set (T27), never by a
  second read.
- **Why:** with one test year, a gap of a fraction of a µg/m³ could be luck. The interval shows
  that, and a wording rule fixed in advance stops the prose from being softened after the result
  is known.
- **Note:** the live snapshot covers only a few weeks, so its intervals will be wide. That is
  reported as it is, not worked around.
- **Wording:** the owner chose "say 'not clearly better'". Vale bans "clearly", so the label is
  "no clear difference", with the same meaning. A third label, `worse`, covers an interval wholly
  below zero.
- **Alternatives:** no interval, with the limits page saying the comparison has no error bars
  (offered, not chosen); report the range with no wording rule (offered, not chosen).
- **Status:** Active. **Frozen.** Owner's choice, 2026-11-21, before any result was seen. Adds to
  D-009 without changing it.
  *Refined 2026-12-05 (D-078), before any result:* blocks are calendar days, the score on a
  resample is pooled MAE, and the module `airwatch.evaluation.bootstrap` holds the parameters.

---

## D-046 · 2026-11-22 · The core suite's speed: what was cut, and CI's 75 s limit (#83)

- **Found:** the core suite had crept to 29–31 s wall on the owner's PC (about 25 s as pytest
  reports it), at D-035's 30 s line. Measured, not guessed:
  - the lint, Biome and comment-ban scope tests walked all of `.venv` (39,478 files) before
    dropping it, about 2 s per scan, five scans a run;
  - each of the 4 workers imported Prefect (about 2 s) just to collect two flow test files.
  - The rest is spread across pandas inside the property tests, as D-035 found; no hotspot.
- **Fixed, same tests and the same Hypothesis examples:** the scans skip ignored top-level
  folders before entering them (`tests/project_files.py`; old and new results diffed, identical),
  and the flow module comes through a `daily` fixture, with a static test keeping Prefect out of
  test files' top-level imports. Collection went from 4.3 s to 2.2 s. Paired runs against `main`
  saved about 4.7 s; wall time on the owner's PC is now about 26–28 s.
- **Worker count re-measured:** 6 workers were no better than 4 within the noise (26–28 s
  each); D-035's 4 stands.
- **The limit:** CI fails the core test step when it runs over **75 s** (`SUITE_BUDGET_S`, read
  by the plugin in `tests/suite_budget.py`; timing starts before collection). The same commit
  took 26–52 s on CI's shared runners, with coverage, so a 30 s limit there would fail at
  random. 75 s is about 1.45 times the slowest run seen: it catches real creep, such as a heavy
  import or a slow new test, without flaking. A bad value is a usage error, so a typo can't
  switch the check off. Unset, as on the owner's PC, nothing is timed.
- **The 30 s goal stays** (SPEC § Testing), measured by hand on the owner's PC.
- **Alternatives:** a 30 s limit on full local runs (it would fail now and then on a busy PC);
  both limits; report the time without failing (all offered, not chosen). Fewer property
  examples stays rejected (D-035).
- **Status:** Active. Owner's choice, 2026-11-22 (the CI limit). Refines D-035.
  *Refined 2026-11-24 (D-057):* the goal is the median of three quiet runs; tests
  distribute by group.
  *2026-12-01:* the 75 s limit now fails at random on CI (one commit 44 to 93 s); the fix is
  #163, chosen by the owner from measured runs. The limit is unchanged until then.
  *Refined 2026-12-02 (D-070):* CI's limit is 135 s, by this entry's own 1.45 rule.
  *Refined 2026-12-09 UTC (D-090, #246):* 213 s, the same rule on seven measured runs.

---

## D-047 · 2026-11-22 · AirNow's missing instrument number is -1, a named marker (#57)

- **The problem:** every hourly row has a `poc`, the number AQS gives each instrument at a site
  (a non-null `int16`). AirNow gives none, and the parser wrote a bare `0`. Code that groups,
  joins or deduplicates by `(site_id, poc)` had to know that 0 meant "unknown". EPA's formats
  describe the POC as a one- or two-digit number, so 0 could be a real instrument.
- **Decision:** AirNow rows carry `POC_NOT_GIVEN = -1` (`airwatch.observations.schema`), outside
  the 0–99 range, so it can't be read as a real instrument. `validate_hourly` enforces it as
  structure: AirNow rows must carry the marker, and AQS rows must be in 0–99.
- **Checked against real data:** the project's AQS history before 2025 (160 site-years,
  1,080,807 rows) has only POC 3; a live AirNow day passes the new rule.
- **Earlier outputs:** forecast records hold only counts per rule, so none differs. The private
  validation reports list example rows with their POC: AirNow examples read 0 up to the
  2026-11-23 report and -1 after it.
- **Alternatives:** keep 0 and name it (least change, but 0 is a legal POC); a nullable `Int16`
  with `pd.NA` (pandas drops missing keys when grouping by default and can't compare them with
  `==`, so the duplicate, flat-line and instrument checks would each need changing, and AirNow
  rows could quietly drop out of a check). Both offered, not chosen.
- **Status:** Active. Owner's choice, 2026-11-22.

---

## D-048 · 2026-11-22 · Mutation testing: mutmut 3, on demand in CI or WSL, never blocking (#42)

- **Tool:** mutmut 3.8.1 (PyPI, 2026-10-28), a dev dependency. It needs `fork`, so it runs on
  Linux only: GitHub's runners, or WSL on the owner's PC.
- **Where (owner's choice):** a hand-started GitHub job (`.github/workflows/mutmut.yml`,
  dispatch only) that lists the survivors in its summary, and the same command in WSL
  (DEVELOPMENT.md). Run after changing a mutated module, before its merge. It never blocks a
  merge, since a survivor needs a judgement: killed by a new test, or explained in the journal.
- **Why both:** they run in different zones. WSL runs on Chicago time, CI on UTC. The first run
  found two `issue_time_utc` mutants that passed only because WSL's zone equals the issue zone;
  tests now move the process zone (POSIX only).
- **Scope:** `src/airwatch/timeutil.py` and `src/airwatch/config.py` (`[tool.mutmut]`); T15
  extends `only_mutate` with `features/`, `forecast/record.py` and `training/split.py`.
- **The copy:** mutmut tests a copy of the repo, so `also_copy` lists every tracked top-level
  entry (a test keeps that list complete). Two repository checks are deselected inside the
  copy only, because they check the repo itself and the copy's `src/` is mutmut's generated
  code: the comment-ban baseline, and the `also_copy` test (the copy has no git). Both still
  run in the normal suite. This scopes checks away from generated files, as D-029 allows.
- **First run (2026-11-22, WSL, 12 CPUs):** 65 mutants, 2 min 3 s; 51 killed, 14 survived.
  Three were real gaps, now killed (the two above, and a `tzinfo` whose offset is `None`). The
  other 11 change only an error message's text, which the tests deliberately don't pin. After
  the new tests: 54 killed, 11 survived, 1 min 50 s.
- **Alternatives:** a weekly scheduled run as well (a job to watch, and GitHub's cron can be
  late or dropped); WSL only (depends on remembering, and tests only Chicago time). Both
  offered, not chosen.
- **Status:** Active. Owner's choice, 2026-11-22. Scope refined by D-059 (2026-11-24): the
  must-never modules are mutated too, and the test selection includes `tests/integration`.
  D-060 (2026-11-25): the validation properties have no deadline, so a timing failure under
  mutmut is never counted as a kill.
  *2026-12-09 (#248, owner's choices):* GitHub is the default, WSL the fallback (the PC stays
  free). A dispatch names the modules a change touched (`modules`, empty for the whole list);
  the job picks their mutants by name pattern (`mutmut run "airwatch.<module>.*"`, mutmut
  3.9.0's `fnmatch` filter) through `airwatch.devtools.mutmut_select`, which refuses a path not
  in `only_mutate`, and never rewrites `pyproject.toml`. Runs wait in line, one at a time
  repo-wide (`queue: max`, first in first out). The limit is 90 min for chosen modules and 360
  for the whole list (13,594 mutants: 128 min on 2026-12-09, 542 survivors, 1,514 `no tests`,
  16 timeouts, never yet sorted). A blank `modules` reaches the job empty, so it runs the whole
  list under the whole list's limit. The summary names the modules, the minutes
  and their survivors, and the log keeps the list too. The known-number run on `handler.py`
  reproduced #235's 1,653 mutants and 44 `no tests` in 17 min; 2 more survivors than WSL's 31
  pass only on UTC, this entry's zone lesson again (#255).
  *2026-12-10 UTC (#255, merged #258):* two watchdog tests move the process zone off UTC, and
  the rerun on GitHub left WSL's 31 survivors, the two zone mutants killed.
  *2026-12-15 (#335):* refined by D-110: a `no tests` mutant is left only in pure wiring, its
  reason written on the `def` line; one in a rule gets an offline test.
  *2026-12-15 (#342):* the copy's folder, `mutants/` (gitignored), is scoped out of the three
  disk-walking scope tests (the comment ban's folder scope, Ruff's and Biome's coverage), as they
  already skip the docs build's `site_build/`: a WSL suite run after a mutmut run failed them on
  it. The skipped name is tied by a test to mutmut's own `mutants_dir`, and another fails if it
  leaves `.gitignore`, so it only ever covers generated files (D-029's scoping).
  *2026-12-16 (#363):* refined by D-111: the per-change run stays; no second whole-list run
  and full sort before go-live, and no test pins a message's wording only to kill a mutant.

---

## D-049 · 2026-11-23 · The lock PR is opened with a GitHub App token (#115, refines D-027)

- **Decision:** `uv-lock-upgrade.yml` pushes the branch and opens or edits its PR with a
  short-lived installation token from a private GitHub App, minted by
  `actions/create-github-app-token` (v3.3.0, pinned by SHA). The job's `GITHUB_TOKEN` is
  read-only. The CI dispatch step is deleted. Commits are the App's bot user's
  (`<slug>[bot]`, noreply email `<user id>+<slug>[bot]@…`, the id looked up through the API).
- **Why:** D-027's dispatch didn't make the PR mergeable. Seen on 2026-11-23 with #114:
  - The PR's own `pull_request` run was held at `action_required` until a person approved it.
  - The dispatched CI passed on the same commit, but the `main` ruleset didn't count it: the
    merge API answered "4 of 4 required status checks are expected".
- **Facts (read 2026-11-23):**
  - GitHub's "Triggering a workflow" page: events from `GITHUB_TOKEN` create no new runs,
    except `workflow_dispatch` and `repository_dispatch`. A PR it opens or updates creates
    `pull_request` runs "in an approval-required state". A GitHub App installation token or a
    PAT "lets `pull_request` workflows run automatically".
  - An installation token expires after 1 hour (GitHub's installation-token page), and the
    action revokes it in its post step unless `skip-token-revoke` is set (its README).
  - The README's own recipe sets git's user to the App's bot user, as above.
  - The action takes `client-id`; `app-id` is deprecated. v3.4.0 (2026-11-18) was inside the
    7-day cooldown that Dependabot keeps for actions, so v3.3.0 (2026-10-12) is pinned.
- **The App:** private ("Only on this account"), installed on this repo only, webhook off,
  repository permissions Contents and Pull requests read and write (Metadata read is
  automatic). The workflow asks for only those two. Client ID in the repo variable
  `LOCK_APP_CLIENT_ID`, private key in the repo secret `LOCK_APP_PRIVATE_KEY` (TOKENS.md).
  Once it works, the repo setting "Allow GitHub Actions to create and approve pull requests"
  that D-027 needed can be turned off.
- **Alternatives:**
  - Keep `GITHUB_TOKEN`, drop the dispatch, and approve the PR's run by hand each week: no new
    credential, but a weekly click before the PR has any counted checks.
  - A fine-grained PAT: the PR and pushes are the owner's, and it expires (at most a year).
  - D-027 rejected both an App and a PAT as extra credentials; that was before the dispatch
    was seen not to count.
- **For #113:** the watchdog needs a GitHub credential to start this workflow. If the same App
  can serve (the Lambda minting a token from the key in SSM), #113 uses it: one key to rotate.
- **Status:** Active. Owner's choice, 2026-11-23.

---

## D-050 · 2026-11-23 · Timeline review: dates kept, one check-in on 12-12 (#120, refines D-014)

- **Decision:** the review D-014 set for 2026-11-25, held two days early with the owner. All
  dates America/Chicago.
  - **Dates kept:** cut line **Wed 2026-12-16**, research freeze **Wed 2026-12-23**. The owner's
    time stays as planned, about 30 h from 11-26 to 12-16.
  - **One check-in, Sat 2026-12-12:** keep the cut line or move it later, once.
    - Decided only by what is done, what is left and the owner's free time, never by any
      model's scores.
    - Any move is written as a new D-entry that day, before any test result is seen.
    - The freeze moves by the same number of days, so the test-and-write-up week stays a full
      week.
    - At most one week: cut line no later than 2026-12-23, freeze no later than 2026-12-30.
  - **Cut order unchanged:** the TCN, then the per-monitor map, then AQS re-scoring.
  - **Work added since the plan:**
    - Required, planned in like any task: #78 (the CAMS forecast saved daily), #79–#82 (the
      write-up's build work) and #112 (mutation tests on the must-never rules).
    - Fill-in, done in gaps (such as a long model search) or after the freeze, which allows
      fixes: #113, #86, #87.
    - None of it goes on the cut list.
  - **The 14-day live check (T29) counts from the headline model going live (T23).** Days
    forecast by persistence alone don't count. SPEC success criterion 1 says so.
  - **Soft waypoints** (signals for the check-in, not deadlines; missing one changes nothing by
    itself):
    - **Sun 11-29:** weather data in (T14); the CAMS forecast saved daily (#78).
    - **Sat 12-05:** T12b, T15, T16 (with the 3 baselines), T17.
    - **Sat 12-12 (check-in):** T18–T20, T22, #79, #81.
    - **Wed 12-16 (cut line):** T21, T23, T24, T25, T26, #80, #82, #112.
- **Why:**
  - The skeleton was live on 2026-11-22, three days early: 14 tasks (10 medium, 4 small) in
    about 4 days, then two days of test hardening.
  - What is left before the cut line is about twice that, and the model work is the least
    predictable part (full searches up to 6 h each), so the buffer is kept rather than spent.
  - The owner is unsure of their free time near mid-December, hence a cut line that can move.
    A single fixed check-in, bounded to one week, keeps the move a calendar decision (D-014's
    rule) rather than one that slides a day at a time.
  - Moving the freeze with the cut line protects the delivery week: in the last project the
    delivery path's bugs surfaced three days before the deadline.
  - Counting the live check from T23 proves the published model runs daily, which is what T29's
    dependency on T23 means.
- **Alternatives:**
  - More owner hours (45 h or more), first chosen and then withdrawn by the owner: 30 h stands.
  - A check-in on Wed 12-09 (the agent's suggestion), any time up to 12-16, or two check-ins
    (12-02 and 12-09); the owner chose Sat 12-12.
  - A fixed freeze while the cut line moves; a move of up to two weeks, or no limit.
  - Counting persistence days toward the live check (already passing, but it proves the
    pipeline rather than the published model), or starting it after the freeze (over the
    holidays, when a failure is slower to notice).
- **Facts:** clock checked 2026-11-23 19:38 CST (2026-11-24 01:38 UTC). No test-period result
  has been read (D-008). Thanksgiving is Thu 11-26, the first day of the deepening phase.
- **Status:** Active. Owner's choices, 2026-11-23. Next review: the 2026-12-12 check-in.
  *2026-12-12 (#306, D-105):* the check-in kept the cut line at 2026-12-16 and the freeze at
  2026-12-23; the one move is not used.

---

## D-051 · 2026-11-23 · Weather: GFS Global, 8 variables, the 72-hour rule (#19, refines D-007)

- **Decision:**
  - **Training weather:** Open-Meteo's Historical Weather API with `models=era5`, fixed. Not
    "best match", which mixes in ECMWF IFS from 2017; not ERA5-Land, which lacks most variables.
  - **Forecast weather (the test rebuild, the forecasts-only variant and live):** one model,
    `models=gfs_global` (NOAA GFS Global), in the Previous Runs API and the Forecast API alike.
  - **Variables (8, hourly):** `temperature_2m`, `relative_humidity_2m`, `wind_speed_10m`,
    `wind_direction_10m`, `precipitation`, `surface_pressure`, `cloud_cover`,
    `shortwave_radiation`.
    - Dew point is left out: it is computed from temperature and humidity, so it duplicates them.
    - Boundary-layer height is left out: it is in ERA5, but the forecast archive has none.
  - **Where:** each monitor's own coordinates (10 points). Points in the same grid cell repeat
    the same values.
  - **Lead rule (replaces SPEC's 24/48 h split):** the test rebuild and the forecasts-only
    variant take `_previous_day3` for every hour of D+1: the last GFS run started at or before
    72 h ahead of that hour. The live run takes the newest run published before it starts, and
    records that run's start time (the metadata's `last_run_initialisation_time`).
- **Why the lead rule changed:** the leakage rule is "only what was published before the issue
  time"; the archive instead offers fixed offsets counted back from each *valid* hour. The
  target day is a Phoenix day (UTC−7 all year), 07:00 UTC on D+1 to 07:00 UTC on D+2, and the
  issue time is 12:00 UTC in winter and 11:00 UTC in summer.
  - `_previous_day1` (SPEC's rule for the first 24 h) always lands on runs started at or after
    06 UTC on day D, 5–6 h or less before the issue time, so it leaks or nearly leaks for every
    hour it covers. GFS appears 5.35–6.29 h after it starts (the readings below).
  - `_previous_day2`, every hour (this entry's first draft, from a Chicago-day reckoning): the
    last hour or two (06:00 UTC, and 07:00 UTC for end-stamped sums like precipitation) land on
    the 06 UTC run of day D. In summer it starts 5 h before the issue time and appears after
    it; in winter it starts 6 h before and may appear minutes before it. A leak or a near miss
    either way.
  - `_previous_day3`: the newest run any hour can use is the 06 UTC run of D−1, published about
    a day before the issue time. Safe whatever GFS's delay, up to about 29 h.
  - The cost is small: at Phoenix, February–December 2024 (the development period; 8,040 hours,
    against ERA5), GFS's mean absolute error grew from 2 to 3 days ahead by about 1–4%
    (temperature 2.64 → 2.69 °C, wind 4.48 → 4.51 km/h, humidity 8.75 → 9.11%). Live's
    forecasts are made 31–55 h ahead, so the test errs pessimistic, never flattering.
- **Facts (checked 2026-11-23 to 11-24 UTC, Phoenix, 33.45 N 112.07 W):**
  - Open-Meteo docs: `_previous_day1` is "the value predicted 24 hours before valid time",
    `_previous_day2` 48 hours. "Most models are archived from January 2024." There is no
    previous-runs archive for the Air Quality API (CAMS).
  - **Real archive starts:** GFS Global, all 8 variables, 2024-01-20 12:00 UTC at
    `_previous_day2`, and 2024-01-21 12:00 UTC at `_previous_day3` (the bulk download,
    2026-11-24: the first 36 hours from 2024-01-20 are empty at every site); ECMWF IFS 0.25°
    2024-02-05, and its `shortwave_radiation` only from 2024-03-07. No gaps after the start,
    through 2025-12-31. The `gfs025` model name returns nothing; `gfs_global` is the name.
  - **The offset rounds down:** matching `_previous_day2` for 2026-11-22 against named runs
    (Single Runs API, `&run=`) found, for the hours one run alone matched, the last run started
    at or before 48 h earlier. At 10:00 and 16:00 UTC it was the earlier run, not the nearest.
    The Single Runs API had no GFS run from 2024 or 2025 (four dates tried), so the offset
    archive is the only record of past forecasts.
  - **Publication delay (metadata API, `/data/<model>/static/meta.json`):** `gfs_global` is
    served from `ncep_gfs013` (the model the Single Runs API names in its error for
    `gfs_global`). Its 18 UTC run of 2026-11-23 was available 5.35 h after it started;
    `ncep_gfs025`'s same run took 6.29 h (one reading each). CAMS global: 2 runs a day, the
    12 UTC run available 9.92 h after it started.
  - ERA5 from 2009 has all 8 variables plus boundary-layer height; ERA5-Land lacks 7 of them.
  - The 10 monitors fall in about 5 cells of a 0.25° grid. The two Pinal County monitors are
    about 60 km south of central Phoenix.
  - Terms: non-commercial use under 10,000 calls a day, 5,000 an hour, 600 a minute, 300,000 a
    month; CC BY 4.0; CAMS attribution required on the air-quality data.
- **Alternatives:**
  - ECMWF IFS 0.25°: about 6 weeks less complete history. Best match: its model mix shifts by
    place and lead.
  - SPEC's 24/48 h split, and `_previous_day2` for every hour: both leak (above).
  - `_previous_day2` with a `_previous_day3` fallback for the last hours: also safe and a little
    closer to live, but a two-case rule that leans on GFS's delay staying under about 11 h. The
    owner chose the one-offset rule for simplicity.
  - Moving the issue time (e.g. to 07:00 Phoenix, 14:00 UTC all year) would let
    `_previous_day2` work with about 1 h 40 min to 2 h 40 min of margin. Not taken: D-019 is
    Frozen, and the gain is the 1–4% above.
  - Dew point kept: a duplicate feature. One city-centre point: weather 60 km off for two
    monitors.
  - The models were not compared on accuracy: that would mean choosing by results.
- **Checks:** one property test of the lead rule: on every target day 2009–2030, in both
  seasons, every hour of the Phoenix day (and the end-stamped hour after it) uses a run published
  before the issue time, given a generous delay. The live job's recorded run start times show the
  margin holds in practice.
- **Status:** Active. Owner's choices, 2026-11-23. *Credited 2026-12-12 (#301, owner's
  choice, the recommended option):* the page's credits name the weather as a model input
  (ERA5 history for training, GFS each day, through Open-Meteo) and credit ERA5's source,
  the Copernicus Climate Change Service, with the licence's notice (v1.2, 5.1.1) for
  `ERA5_YEARS` and its 5.1.3 statement, though the page shows no ERA5 value.

---

## D-052 · 2026-11-24 · CAMS: the history is stitched; "as issued" is the issue day's 00 UTC run (#19)

- **Decision:**
  - **The archive is stitched** (the #19 check). Open-Meteo's CAMS global history takes each
    hour from the first 12 hours of a run, so on paper CAMS forecasts 0–11 h ahead. A real
    day-ahead CAMS forecast at our issue time is 31–54 h ahead.
  - **The test year's CAMS baseline uses the stitched history.** No as-issued CAMS forecast from
    2025 survives, and D-009 (Frozen) keeps CAMS as a baseline. The write-up says this bar is
    stronger than CAMS really was live, and gives the measured gap below. CAMS's score is never
    adjusted by the gap.
  - **"As issued"** (the gap check below, and the live save, #78) means the CAMS global run that
    started at **00 UTC on the issue day** D: the newest run on a normal morning (owner's choice,
    2026-11-24). A later run is never used. The live save records the run it really got, so the
    premise is checked as days accrue.
  - **Daily mean:** CAMS `pm2_5` is an instant value per hour. A monitor's daily mean is the
    mean of the 24 hourly stamps in the local day's half-open window (`city_tz`, the same day
    as our target, D-005), and all 24 must be present; a day with any gap has no CAMS value and
    is listed.
  - **The gap, declared before any number is seen:** over target days from 2026-04-03 (the
    first whose as-issued run, 2026-04-02 00 UTC, is kept) to the day the check runs, each
    monitor-day with an as-issued mean, a stitched mean and a valid observed mean (AirNow,
    ≥ 18 hours): the MAE of each against the observed mean, their difference, and the mean
    absolute difference between the two CAMS means; skipped monitor-days are counted by reason.
    Descriptive only: never used to choose, tune or correct anything.
- **Why the 00 UTC run:** at the issue time (12:00 UTC in winter, 11:00 UTC in summer) it has
  been out about 2.2 h in winter and 1.2 h in summer on the readings below. The day before's
  12 UTC run is always out but 12 h staler, and would make CAMS look worse than it is live,
  flattering our model. If the 00 UTC run is ever late, this choice understates the gap, which
  errs against us.
- **Facts (checked 2026-11-24 UTC, central Phoenix and the 10 monitors):**
  - Docs (open-meteo.com/en/docs/air-quality-api): CAMS global, 0.4°, 3-hourly, 5-day forecasts,
    "August 2022 onwards", updated every 12 hours; `pm2_5` is instant, in µg/m³ (the response
    spells the unit with a Greek mu, `μg/m³`). The docs don't say how past data is built.
  - **Stitched:** 12 runs (00 and 12 UTC, 2026-11-01 to 11-21) against the history: equal at
    every lead 0–11 h in 12 of 12, and at leads 12–23 h in 0–2 of 12; differences at 24–45 h
    reached 20 µg/m³.
  - **No offset archive:** `pm2_5_previous_day1` to `_day3` are empty on every date tried
    (2022–2026), in the Air Quality and Previous Runs APIs alike. The Previous Runs API's plain
    `pm2_5` equals the history exactly.
  - **Single runs** (Single Runs API, `models=cams_global`, `&run=`): from the 00 UTC run of
    2026-04-02 (none on 2026-04-01 or earlier), 121 hours each. Missing to 2026-11-23: the 12 UTC
    runs of 05-10, 05-12, 06-24, 06-28, 08-27 and the 00 UTC run of 06-25. A missing run inside
    that span answers with every value empty; one before it, with an error naming the model
    `cams_global_greenhouse_gases`. The values are still CAMS global's: leads 0–11 h equal the
    `cams_global` history exactly (above).
  - **History:** from 2022-08-04 00:00 UTC (the 3 days before it are empty), no gaps to
    2026-11-23 at any monitor. The 10 monitors fall in 7 grid cells.
  - **Publication delay** (`/data/cams_global/static/meta.json`): the 00 UTC run of 2026-11-24
    appeared 9.80 h after it started; the 12 UTC run of 2026-11-23, 9.92 h (D-051).
  - Terms: the attribution to the CAMS ENSEMBLE data provider and to Open-Meteo is required. The
    docs say nothing about showing the values publicly; #78 settles that.
- **Alternatives:**
  - The day before's 12 UTC run: always out in time, but staler than live (above).
  - Both runs, one as a sensitivity: more to build and explain, for a descriptive figure.
  - CAMS scored only on the live record: D-009 is Frozen and lists CAMS on the test.
- **Status:** Active. Owner's choice, 2026-11-24. The live save: D-053.
  *Applied 2026-12-16 (#376, D-119):* the gap reaches the data and limits pages through
  `results.json`'s `cams_check`, from the newest full report.

---

## D-053 · 2026-11-24 · The daily CAMS save: as issued, beside the forecast record (#78)

- **Decision:**
  - **What:** each scheduled run saves CAMS global's PM2.5 forecast for the target day at every
    monitor (its own coordinates): the run Open-Meteo's Air Quality API serves at that moment,
    named by the API's metadata read before and after the data, as for live GFS (D-051). A run
    that changed in between is refused.
  - **Which run:** the as-issued run is 00 UTC on the issue day (D-052). A run started later is
    refused (`run_after_as_issued`), never saved as issued. An older run (the 00 UTC run not yet
    out) is saved with its own start: what was really there.
  - **Where:** `records/forecast_date=<target>/cams.json` in the private bucket, create-only,
    beside `forecast.json`. `records/` keeps every version; `raw/` expires old ones, and an
    as-issued forecast can't be fetched again from the live API.
  - **Holds:** per monitor, the 24 hourly values of the target's local day, the hours present
    and the daily mean (D-052's rule: all 24, else none); the run's start and publication time;
    the issue time and whether the run was published before it; the fetch time (all UTC, with
    zone); the source and model.
  - **When and how it fails:** after the forecast is recorded and published, and after scoring
    and `history.json`, so a failure can't stop or undo either. A failure is logged by type and
    fails the run, as scoring does (D-042). A second run the same morning finds the file and
    fetches nothing. A dry run fetches and builds but writes nothing.
- **Public display: allowed, with notices.** Open-Meteo's data is CC BY 4.0: credit, a link to
  the licence, changes indicated, and a link to Open-Meteo where the data is shown. The
  Copernicus licence (v1.2, Nov 2019) allows any lawful use, including "communication to the
  public" and "adaptation" (4.2). A page showing these values (a later task, D-044) carries
  "Contains modified Copernicus Atmosphere Monitoring Service information <year>", says that
  neither the European Commission nor ECMWF is responsible for any use of it (5.1.2, 5.1.3), and
  credits Open-Meteo. Until then the values stay in the private bucket, and test fixtures keep
  synthetic values.
- **Why:** persistence and climatology can be recomputed later; CAMS as issued can't from the
  live API. The Single Runs API keeps runs too (D-052), but its timing is unrecorded, and the
  live API is what a forecaster would have read.
- **Facts (checked 2026-11-24 about 13:10 UTC, central Phoenix):** the live API's values for
  2026-11-25/26 equal the 00 UTC run of 2026-11-24 from the Single Runs API in 48 of 48 hours;
  the metadata named that run before and after the fetch (published 09:48 UTC). The next run
  (12 UTC) appears about 22 UTC, so a run at the 06:00 Chicago issue time normally gets the
  as-issued run. Terms: open-meteo.com/en/licence and /en/terms (free API non-commercial: private
  or non-profit sites without subscriptions or ads), apps.ecmwf.int/datasets/licences/copernicus/.
- **Alternatives:**
  - The Single Runs API: the same values, an unrecorded delay. Kept for a backfill if a morning
    is missed.
  - Saving the hourly values only, or the mean only: the hours keep the rule recomputable, the
    mean keeps the record readable; both are small.
  - Saving under `raw/`: old versions expire there.
- **Status:** Active. 2026-11-24. The first real file (`forecast_date=2026-11-26`) was
  checked on 2026-11-25; #78 is closed. *Shown 2026-12-12 (#31, D-103):* the page shows
  mean errors computed from these saves, with the licence's notice (5.1.2), its statement
  (5.1.3) and the link to Open-Meteo, the wording re-read from the licence that day.

---

## D-054 · 2026-11-24 · Validation's remaining classes: entity, key reuse, dates, units (#20, T12b)

- **Decision (owner's choices, 2026-11-24):** a fault in the pipeline or a source stops the run;
  a problem limited to some rows warns; an instrument change is counted.

  | Class | Rule | Severity | Rows |
  | --- | --- | --- | --- |
  | Wrong entity | a row from a site that isn't listed (`site_not_listed`) | hard | excluded |
  | Wrong entity | AQS places a listed site outside the city's CBSA, or lacks it | hard | none |
  | Key reuse | a site's AQS, AirNow and our positions > 1 km apart (`site_moved`) | warn | none |
  | Key reuse | AQS's instrument isn't `AIRNOW_METHOD`'s (`airnow_method_stale`) | warn | none |
  | Key reuse | an instrument's method changes (`method_changed`, each change) | info | kept |
  | Dates | an hour that hasn't ended at run time (`future_hour`) | hard | excluded |
  | Dates | an AQS hour outside its monitor's dates (`outside_active_period`) | warn | excluded |
  | Units | AirNow rows dropped for a unit other than µg/m³ (`unit_mismatch`) | warn | none |
  | Weather dates | an hour outside its file; a run after its hour; early availability | hard | none |
  | Weather values | outside its physical range (`outside_physical_range`) | reported | kept |

  - **AirNow ranges (the T12a box, refines D-033):** AirNow rows carry no method, so each is
    judged against its own site's instrument: `AIRNOW_METHOD` in `observations/sites.py`, the
    site's open hourly AQS monitor (POC 3 at every site). Seven sites run method 182 (−10 to
    5,000), JLG Supersite 638 (0 to 10,000), the two Pinal sites 170 (−10 to 975). A site with
    no listed instrument is unverified (hard), as D-032 does for AQS. The list is fixed in code
    so the daily run needs no AQS call; the AQS report warns when AQS's records disagree, and
    the list changes only by a reviewed edit.
  - **Reference data** (`validation/reference.py`): AQS's `monitors/bySite` records and AirNow's
    `Monitoring_Site_Locations_V2.dat`. Only the report fetches them; the daily run carries
    none, so the four rules that need them don't run there. Neither holds a measurement.
  - **1 km** is the site list's existing tolerance: AQS and AirNow publish positions up to
    0.57 km apart for the same monitor (Glendale), and the two closest monitors are over 2 km
    apart (a test checks both).
  - **Each excluded row is counted once**, by the first rule that excludes it: unlisted site,
    future hour, unverified method, outside the valid range, outside the active period (a
    property test).
  - **Units** are checked where the unit is still known, when each source is read: AQS stops
    parsing on another unit, Open-Meteo and CAMS refuse the response (`unit`), AirNow drops the
    row and the report now counts it apart. Each has a test with a planted bad unit.
  - **Weather's location** is checked when a response is read (`grid_too_far`), at the
    coordinates in `SITE_COORDS`, which `site_moved` now checks against AQS and AirNow.
  - **Physical ranges:** percentages 0 to 100, direction 0 to 360°, rain, wind, sunlight and
    PM2.5 never negative; generous upper bounds and −60 to 60 °C, 500 to 1,100 hPa, far outside
    anything Phoenix sees. Values outside are kept as received (D-031); the features (T15)
    decide what to do with them.
  - The flat-line rule (D-033) is unchanged.
- **Measured before deciding (2026-11-24):**
  - Every AQS hourly row lies inside its monitor's open period; each site's history starts on
    its monitor's open date. All 10 sites are in CBSA 38060 in AQS and AirNow; each has one
    position in AQS, equal to `SITE_COORDS`; AirNow's are within 0.57 km.
  - AQS's hourly rows all come from POC 3. Seven method changes, each a clean switch in one
    month (West Phoenix 181 → 170 → 181 → 182, a loaned instrument), none a reused ID.
  - Two weeks of AirNow (2026-11-09 to 11-22): no hour outside its own site's range.
  - Weather and CAMS: 81 values outside the physical ranges, all GFS-archive cloud cover at
    exactly −1 or 101 % (37 and 44, every site, 2024 to 2025): rounding at the ends of the range.
- **Why:** the owner's day-one rule, whole problem classes on every source (D-021). Stopping on
  a fault and warning on a limited problem is D-033's split, kept.
- **Alternatives (rejected by the owner):** every new rule a warning; the location rules hard
  too; looking the AirNow instrument up in AQS on every run (an AQS call and key in the daily
  run, and AQS lags months); keeping the widest AirNow range.
- **Status:** Active. Owner's choices, 2026-11-24. Refines D-021 (T12b done) and D-033 (AirNow
  ranges per site). *Refined 2026-11-25 (D-062):* the features clip the −1 and 101 % cloud
  cover to 0 and 100; the report keeps counting them. *Refined 2026-12-14 (D-106):* a fifth
  reference rule, `aqs_quarter_missing`.

---

## D-055 · 2026-11-24 · The scheduled run reports a foreign error by type (#86, refines #56)

- **Decision:** `daily_job` re-raises any error from someone else's code as `JobFailedError`,
  whose message is the target day and the error's type ("2026-11-25: daily job failed:
  ValueError"), raised `from None` so the printed traceback drops the original and its message.
  Our own `ReportableError`s pass through unchanged; `KeyboardInterrupt` and other non-`Exception`
  errors are never caught. Scoring logs a failed day as "<day>: scoring failed (<type>)" with no
  traceback, and `ScoringError` (days and type names only) becomes a `ReportableError`.
- **What changes for the run:** it still ends Failed, so the watchdog and alerts behave as before,
  and the minutes are still filed first. Prefect's log shows the type and the frames of our own
  code, no longer the foreign message or the frames below it.
- **Why:** #56's rule (errors by type; only our own messages printed) held on the command line
  but not on the daily path, where Prefect logs the full exception. A message from pandas,
  botocore or httpx can quote a cell, a bucket key or a URL.
- **Cost:** debugging a scheduled failure needs a local rerun to see the foreign message. A
  dry run reproduces any day (`python -m airwatch.forecast.run`), so that is cheap.
- **Alternatives:** filtering Prefect's log handler (it sees formatted text, too late to judge
  what is data); keeping the chain and trusting Prefect's private logs (breaks the rule on the
  path that runs every day).
- **Status:** Active. 2026-11-24.

---

## D-056 · 2026-11-24 · Python releases wait 7 days in the weekly lock job (#122, refines D-027)

- **Decision (owner's choice, 2026-11-24):** the weekly lock job runs
  `uv lock --upgrade --exclude-newer "7 days"`, the same wait Dependabot's cooldown gives Actions
  updates. Only the job sets it: `pyproject.toml` has no `exclude-newer`. A new or raised
  minimum (`>=` or `==`) must be a release at least 7 days old. An urgent release is taken by
  hand with a one-week exemption on the job's line (DEVELOPMENT.md). A test checks the job's
  command, that only such exemptions may follow it, and that the wait equals Dependabot's.
- **Facts (uv 0.13.9, tried 2026-11-24 on a copy of the project):**
  - uv turns "7 days" into a cutoff at each run ("Resolving despite existing lockfile due to
    addition of global exclude newer <timestamp>").
  - A lock made with the flag leaves `uv.lock` unchanged for a later `uv lock --locked` without
    it, so local runs agree with the job.
  - With `--upgrade`, uv ignores locked versions newer than the cutoff: it re-resolves to the
    newest release before it, hence the exemption for an urgent release.
  - Our minimums are set to the newest release when a package is added (boto3>=1.44.6 on 11-18),
    so a cutoff in `pyproject.toml` would fail every local lock for that package's first week.
    By the next run (2026-11-30) every current minimum is over 7 days old (PyPI upload times),
    including the `zensical==0.1.3` pin and its `zensical-ui==0.0.43`.
  - uv's docs: `exclude-newer` takes a timestamp or a duration ("30 days", "P7D"), compared with
    each file's upload time; `exclude-newer-package` sets or disables (`false`) the cutoff for one
    package (docs.astral.sh/uv/reference/settings/#exclude-newer and #exclude-newer-package,
    docs.astral.sh/uv/concepts/resolution/#reproducible-resolutions, read 2026-11-24).
- **Why:** #119 opened with filelock 4.3.1 two minutes after its upload. A week lets a broken or
  malicious release be found and yanked before it reaches the lock.
- **Alternatives (rejected by the owner):** the cutoff in `pyproject.toml` for everyone (an
  exemption for every new minimum until it ages); no wait, holding each lock PR by hand.
- **Status:** Refined by D-063 (2026-12-01): the wait moved into `pyproject.toml`, and the second
  fact was wrong for the job's real output (#150). 2026-11-24.

---

## D-057 · 2026-11-24 · The 30 s goal is the median of three quiet runs; tests grouped by Prefect (#124)

- **Decision (owner's choice, 2026-11-24):** the core suite's 30 s goal (D-035) is judged as the
  median of three back-to-back runs on the owner's PC with other heavy apps closed, pytest's own
  figure. A busy-PC timing is noise and doesn't fail the goal. CI's 75 s limit (D-046) is
  unchanged. The suite distributes with `--dist loadgroup`, and every test using the `daily`
  fixture joins one `prefect` group (`tests/conftest.py`), so one worker imports Prefect instead
  of two or three; a test checks both.
- **Measured (2026-11-24):**
  - Before T14 (`72b8396`) vs `main` (`ea33d84`): summed test time 58.9 → 79.0 s, about +5 s
    wall over 4 workers, all from new tests (validation properties +6.1 s, the daily job +3.7 s,
    weather +3.0 s, leakage properties +1.6 s); no old test slower.
  - The same code: 26.8 to 27.0 s over five quiet runs in the morning; 31 to 35 s in the
    afternoon with a browser and editor busy (CPU about 20%), an 8 s swing.
  - `loadgroup` against `load`, six alternating pairs: about 1.2 s faster on average (−2.9 to
    +1.1 s per pair). `worksteal`: about 1 s faster in three pairs.
  - Profiling a validation property: `run_checks` is about 40% of an example, spread across
    pandas' overhead on small frames, with no single hot spot.
- **Why:** a goal that the same code passes or fails depending on what else the PC is doing
  measures the PC, not the suite.
- **Alternatives (rejected by the owner):** raising the goal to 35 s; keeping 30 s at any time and
  spending hours speeding up the property tests without cutting examples.
- **Status:** Active. 2026-11-24. Refines D-035 and D-046.

---

## D-058 · 2026-11-24 · The watchdog starts the weekly lock run; no GitHub cron (#113)

- **Decision (the shape the owner chose on 2026-11-23: watchdog only):**
  - **Monday 08:00 Chicago** (the existing `retry` call): after the forecast check, a create-once
    marker `reports/lock-runs/date=<Monday>/dispatch.json`, then GitHub's workflow dispatch of
    `uv-lock-upgrade.yml` on `main`, then the returned run ID in `…/run.json`. A second call the
    same Monday finds the marker and dispatches nothing; a dispatch that fails after the marker
    emails how to start it by hand, and isn't retried that week.
  - **Monday 09:00** (the `verify` call): the recorded run is read back; anything but
    `completed`/`success` emails its state and link; no recorded run emails too. A run from
    another workflow is refused.
  - **"Monday"** is Chicago's date of the scheduled time; 08:00 and 09:00 exist every day across
    DST (D-041). A property checks it under four process zones.
  - **Independent checks:** the forecast check and the lock check each run, each failure is
    emailed, and the first is re-raised after both (the Lambda's error alarm still fires).
  - **Drills** keep their own marker (`dispatch-drill.json`), so a drill never uses up a Monday.
  - **The workflow loses its `schedule:`**; a test fails if any workflow gains one. That is
    D-003's rule ("GitHub Actions is for CI only"; the issue said D-001 by mistake).
  - **Token:** a fine-grained token, this repo only, Actions read and write, in SSM
    `/pm25-forecast/github-lock-token`, created by the owner so the value never enters Terraform
    state (as the Prefect key, D-041). The watchdog's role reads only the two parameters and
    writes only `reports/compute-alerts/` and `reports/lock-runs/`.
- **Facts (GitHub's REST docs, read 2026-11-24):**
  - `POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches` with `ref`; the
    workflow must have `workflow_dispatch`; it answers **200** with `workflow_run_id`, `run_url`
    and `html_url` (any other status is treated as refused).
  - `GET /repos/{owner}/{repo}/actions/runs/{run_id}` returns `status`, `conclusion` and `path`.
  - Fine-grained permissions: dispatch needs Actions **write**, reading a run Actions **read**;
    a token can be limited to one repository; at most 366 days.
  - Headers: `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2026-03-10`.
  - Scheduled workflows "can be delayed during periods of high loads" and some "may be dropped";
    in a public repository they are disabled after 60 days without activity. The 2026-11-23 run
    was dropped (no run by 16:12 UTC).
- **Cost:** none added: the same two daily invocations, two HTTPS calls on Mondays.
- **Why:** the owner's rule that a scheduled job runs in one reliable place, with a backup and an
  alert (D-003, D-011). The watchdog already runs every day and already emails.
- **Alternatives (rejected by the owner, 2026-11-23):** a Cloudflare Worker (a second scheduler
  to keep); keeping GitHub's cron as a backup (two triggers for one job).
- **Status:** Active. 2026-11-24. Refines D-027 (the weekly lock job) and D-041 (the watchdog).
  *Refined 2026-12-16 (D-113):* the run still starts each Monday; its PR waits for the test
  read's results to merge.

---

## D-059 · 2026-11-24 · mutmut: the must-never modules and the integration tests (#112)

- **Scope:** `[tool.mutmut] only_mutate` holds D-048's `timeutil.py` and `config.py`, plus
  `weather/leads.py`, plus each module that holds a "must never" rule (the list #112 gave):
  - leakage: `observations/schema.py`, `forecast/run.py`;
  - at most once: `forecast/record.py`, `storage.py`, `monitoring/compute.py`;
  - validation: `validation/checks.py`, `validation/reference.py`;
  - the CAMS record: `weather/cams.py`, `weather/cams_save.py`;
  - scoring: `monitoring/score.py`; the public file: `forecast/publish.py`;
  - the watchdog: `watchdog/handler.py`.

  T15 still adds `features/` and `training/split.py` as they land (`forecast/record.py` is in
  already).
- **Test selection:** `pytest_add_cli_args_test_selection` includes `tests/integration` beside
  `tests/unit` and `tests/property`. Without it, every mutant only the integration tests catch
  was reported as a survivor. A test checks that every offline test folder is selected.
- **Still on demand, never blocking** (D-048): a full run takes 22 to 36 min in WSL (12 CPUs);
  times in DEVELOPMENT.md.
- **Why:** the owner's phase-end rule that every module holding a "must never" rule is in the
  mutation list; the 2026-11-22 audit found by hand the gaps mutmut finds on every run.
- **Alternatives:** the whole of `src/` (slower, and most of the rest is I/O wiring the
  integration tests already cover); keeping the integration tests out to save time (false
  survivors, which hide the real ones).
- **Status:** Active. 2026-11-24. Refines D-048's scope. Scope refined by D-107 (2026-12-15):
  nine more modules, and every module in `src/` either listed or left out with a reason.

---

## D-060 · 2026-11-25 · The validation property tests run with no deadline (#143)

- **Decision (owner's choice, 2026-11-25 UTC):** the three Hypothesis properties in
  `tests/property/test_validation.py` carry `@settings(deadline=None)`, as the two leakage
  properties already did; a test there fails if one loses it.
- **Why:** under mutmut (its trampoline on every call, 12 processes at once) one example took
  252 to 304 ms against Hypothesis's default 200 ms. Hypothesis then fails the test ("Unreliable
  test timings"), and mutmut counts that as a killed mutant, so a mutant no test catches could
  be reported as caught. Reproduced in WSL: 6 of 12 parallel copies failed on
  `test_row_order_never_changes_the_result` with an equivalent mutant active; 0 of 60 runs one
  at a time did. Normally an example takes up to about 60 ms.
- **Not a loosened check:** the deadline isn't part of what these properties prove (row order,
  other sites' rows and exclusions never change a result). Speed is the suite budget's job
  (75 s in CI, D-046).
- **The other property tests keep the default:** their examples take under 1 ms (measured
  2026-11-25), so the slowdown that broke these can't reach 200 ms there.
- **Alternatives (offered, not chosen):** a Hypothesis profile with no deadline loaded only
  inside mutmut's copy (leaves the same flake possible on a busy CI runner); no deadline in the
  default profile for every property test (broader than the evidence).
- **Status:** Active. 2026-11-25. Refined by D-093 (the CV fold-leakage property too, #262).

---

## D-061 · 2026-11-25 · The v1 buckets and the 2023 SageMaker buckets deleted, no copy (#36)

- **Decision (owner's choice, 2026-11-25):** the owner deleted v1's two S3 buckets
  (`air-quality-mlops-data-chicago-2025`: 13 objects, about 31 MB; `mlflow-artifacts-chicago-2025`:
  60 objects, about 890 MB) and the four empty 2023 `sagemaker-*` buckets, in the console,
  without keeping a copy. This settles T30's bucket box early; T30's other boxes are unchanged.
- **Why:** nothing in v2 reads them (no code, infra or notes refer to them), the write-up covers
  v1 in prose only with no links (D-002), and the old repo keeps v1's code. Their contents were
  listed before the owner confirmed, as T30 asks.
- **Alternatives (offered, not chosen):** a local copy first (recommended, as cheap insurance);
  keeping them until T30.
- **Read back:** only the three `pm25-forecast-*` buckets remain, their objects intact.
- **Status:** Active. 2026-11-25. Refines T30's plan ("decided in T30").

---

## D-062 · 2026-11-25 · The V1 feature set: 21 features per monitor and issue day (#21, T15)

- **Decision (owner's choice, 2026-11-25):** `features/build.py` builds one row per (monitor,
  issue day D) for target day D+1, with these 21 features:
  - **PM2.5 history (6),** from the hourly observations (AQS in training, AirNow live),
    co-located instruments averaged per hour first: the daily means of D−1, D−2 and D−3; the
    mean of the valid daily means of D−7 to D−1 (needs at least 4 of them); the highest hourly
    value on D−1; and D−1's hour count. A daily mean is valid with at least 18 hours, the rule
    the target and persistence use (D-034); the D−1 maximum needs a valid D−1.
  - **Weather over the city's local day D+1 (10):** temperature mean and maximum; relative
    humidity mean; wind speed mean, and the means of its east-west and north-south parts (u, v,
    from the direction the wind blows from), never the angle itself; precipitation total;
    surface pressure mean; cloud cover mean; shortwave radiation mean. Instant values use the
    stamps from local midnight up to (not including) the next one; precipitation and radiation
    are stamped at the end of their hour, so they use the stamps after midnight up to and
    including the next one (`airwatch.weather.leads`). A mean needs at least 18 hours; the
    precipitation total needs every hour, since a total with hours missing is understated.
  - **Calendar of D+1 (4):** day of year as sine and cosine, day of week, and a fireworks-day
    flag (4 July or 1 January).
  - **Monitor (1):** the AQS site ID, as a category.
- **Cloud cover outside 0 to 100 % (owner's choice):** the features clip it to 0 and 100. The
  81 GFS-archive values D-054 found are only ever −1 or 101, all at 00, 06, 12 or 18 UTC (where
  one GFS run hands over to the next), on whole-number data: rounding at the seams, not
  readings. The raw files stay as received, and the validation report keeps counting them.
  Training and serving read cloud cover through the same clip.
- **Blanks:** a feature without enough data is left blank (NaN) and its row is kept; the gaps
  are counted. Each model decides how to handle blanks (T16 onward). The label for D+1 lives in
  its own module, so the leakage tests never see it as a feature.
- **What "as known at issue time" covers, by source:** the rule follows each row's `source`, so
  training and serving run the same code on different inputs.
  - **As published** (`airnow`, `gfs_archive`, `gfs_live`): a row counts only if its
    `available_at_utc` is before the issue time. Per weather hour, the newest run left is used.
  - **Stand-ins** (`aqs`, `era5`): AQS's `available_at_utc` is when AQS last changed the record,
    months after any historical issue time, and ERA5's is when it was fetched; filtering on
    either would leave no history at all. So they count by measurement time only: PM2.5 hours
    up to the end of D−1, weather hours inside D+1's window. AQS standing in for AirNow and
    ERA5 for a forecast are the declared skews (D-004, D-007), measured in T22 (the AirNow-vs-AQS
    gap and the forecasts-only variant).
  - In every mode, PM2.5 hours from day D onward and weather hours outside D+1 are never used.
- **Why:** these cover what drives a Phoenix day's PM2.5: the recent level, wind and stagnation
  (speed, u and v, pressure), rain, season, and the fireworks nights. The u and v parts replace
  the angle, whose 359° and 1° look far apart to a model. Radiation is kept as a mean rather
  than a total: the total is the mean times the day's hour count, so it carries the same
  information.
- **Alternatives (offered, not chosen):** a lean 11-feature set; the 21 plus CAMS's own D+1
  forecast (CAMS is a baseline, its history starts in 2022-08, and it is stitched from each
  run's first 12 hours, D-052). For cloud cover: treating the values as missing, or keeping
  them.
- **Status:** Active. 2026-11-25. Refines D-054 (the cloud-cover values it found).

---

## D-063 · 2026-12-01 · The 7-day wait moves into pyproject.toml (#150, refines D-056)

- **Decision (owner's choice, 2026-12-01):** the wait is `[tool.uv] exclude-newer = "7 days"` in
  `pyproject.toml`, and the weekly job runs a plain `uv lock --upgrade`. No workflow passes
  `--exclude-newer`. An urgent release is exempted in `pyproject.toml`
  (`exclude-newer-package = { <pkg> = false }`) instead of on the job's line (DEVELOPMENT.md).
  This replaces D-056's "only the job sets it"; the 7 days, Dependabot's equal cooldown and the
  7-day-old minimums stand. Tests: `tests/integration/test_lock_wait.py` runs the job's and CI's
  exact commands on a fixture with the real `[tool.uv]`, offline, and a local `uv lock` after them;
  `test_ci_config.py` checks the setting, its exemptions and that no workflow command sets one.
- **Facts (uv 0.13.9, tried 2026-12-01 on a copy of the real project; these correct D-056's
  second fact):**
  - A lock made with `--exclude-newer "7 days"` records `exclude-newer-span = "P7D"` under
    `[options]` in `uv.lock`. A later `uv lock --check`, `uv lock`, `uv sync` or `uv run`
    without the same setting reports "removal of global exclude newer": the check fails, and the
    others rewrite the lock without the block. D-056's copy-of-the-project trial missed this.
  - The lock check compares the span setting, not upload dates: a `P7D` lock holding releases
    under 7 days old still passes a check with the same span, so the check gives the same answer
    on any date.
  - With the wait in `pyproject.toml`, the job's lock passes CI's plain check and a local
    `uv lock` leaves it byte-for-byte unchanged. Adding the setting to the 2026-12-01 `uv.lock`
    added only the `[options]` block; no version moved.
  - A per-package `false` exemption lets `uv lock --upgrade-package` take a release under 7 days
    old, a later `uv lock --upgrade` keeps it, and the check passes.
  - Cost: `uv add` of a release under 7 days old fails locally (uv: "only boto3<=1.44.10 is
    available"). D-056 already required new minimums to be 7 days old, so no current rule changes.
- **Why:** one setting read by every uv command can't disagree between the job, CI and a PC. The
  alternatives each leave two places that must match.
- **Alternatives (offered, not chosen):** keep the flag in the job and strip the `[options]` lines
  from `uv.lock` after locking (works, but edits a file uv generates, so a format change in uv
  could break it silently); the same flag on CI's check (not recommended: any local `uv run`,
  `uv sync` or `uv add` strips the block, and the next CI check fails).
- **Status:** Active. 2026-12-01. Refines D-056.

---

## D-064 · 2026-12-01 · Known at the issue time means published strictly before it (#146)

- **Decision (owner's choice, 2026-11-25, for the whole project):** a row is known at the issue
  time only if it was published strictly before it. A row stamped exactly at the issue instant
  (e.g. an AirNow file last modified at 12:00:00 UTC for a 06:00 Chicago issue) is not yet known.
  - `forecast/run.py` `drop_after_issue` drops rows with `available_at_utc >= issue_at` and
    counts them;
  - `weather/cams_save.py` sets `published_before_issue` with `run_available < issue`;
  - the features already follow it (`features/build.py`, `<`; D-062), as does SPEC § Code
    Style's leakage rule (any input with `available_at_utc ≥ issue time` changes nothing).
- **Tests:** the at-issue row is dropped and a row one second earlier is kept
  (`tests/unit/forecast/test_run.py`); a CAMS run published exactly at the issue time is not
  before it, one a second earlier is (`tests/unit/weather/test_cams_save.py`); the leakage
  property draws the delay from 0 seconds, with the 0 case pinned as an `@example`
  (`tests/property/test_forecast_leakage.py`). The CAMS run reference
  (`tests/property/test_cams_runs.py`) uses `<` too; its answer can't change, since the as-issued
  run is out at least an hour before the issue time.
- **Why:** the features (T15) and the live forecast must follow one rule before T23 puts the
  model into the daily run, or a training row and a live row could differ on what was known. In
  practice it's a one-second edge.
- **Alternatives (not chosen):** "at or before" everywhere (would need the spec's leakage rule
  and D-062's features changed instead).
- **Status:** Active. 2026-12-01. Refines D-034 (4).

---

## D-065 · 2026-12-01 · The CV exam's rows, climatology's years and window, the gap day (#22)

- **Decision (owner's choices, 2026-12-01, before any CV result; the recommended options):**
  1. **Exam rows:** a (monitor, target day) row counts in CV when its label is valid (SPEC
     § Target) and its persistence forecast exists (a valid D−1, as live, D-034). Every model,
     persistence and climatology are scored on exactly these rows. **CAMS** gets a second table:
     the exam rows whose CAMS daily mean also exists (from 2022-08), with every other forecast
     re-scored on those same rows.
  2. **Climatology inside CV** is built from each fold's training rows only, the same rows the
     models learn from. For the 2025 test it uses all of 2009–2024, as D-009 says.
  3. **Climatology's window:** each monitor's mean of the valid daily labels within ±15 calendar
     days of the date (a 31-day window, wrapping from 31 December to 1 January).
  4. **The gap day (D-008's embargo):** the last training day is dropped. For validation year Y,
     training targets run from 2009-01-01 to Y−1-12-30, Y−1-12-31 is skipped, and validation
     is all of Y.
- **Facts behind them (2026-12-01, the dev feature table only; no forecast scored):**
  - 2019–2024 holds 21,920 monitor-days. About 20,850 have both a valid label and a valid D−1;
    41 to 68 a year have a label but no valid D−1. From 2022-08-05, 8,384 rows have both.
  - Before each validation year every monitor has 3 to 14 years of history with 200+ valid
    days (the newest, 040213015, has 3 before 2019).
  - On that monitor's 2009–2018 history: by-date means have 1 to 4 values per date and move
    about 3.6 µg/m³ from one date to the next; ±7 days gives 23 to 45 values (0.33), ±15
    days 54 to 93 (0.16), ±30 days 130 to 183 (0.10) but cuts the winter peak from 22.4 to
    19.6 µg/m³. The window was chosen on these properties of the curve, never on a score.
- **Why:** (1) matches what the live forecast can do and keeps D-009's "same rows"; (2) a
  climatology built with the validation year has seen its answers; (3) enough values for the
  newest monitor while keeping the winter peak; (4) keeps every validation year whole,
  including New Year's Day, a fireworks day.
- **Alternatives (offered, not chosen):** (1) score models on every labelled row, or only on
  rows where all three baselines exist; (2) one climatology from all of 2009–2024; (3) ±7 or
  ±30 days; (4) drop the first validation day.
- **Status:** Active. **Frozen** (with D-008 and D-009). Refines D-008 (the gap's side) and
  D-009 (the rows and climatology inside CV).
  *Applied in full 2026-12-05 (#196), no change to the decision:* the CAMS table re-scored only
  the baselines until then; `run_models` now scores each variant's same forecasts on CAMS's
  rows beside persistence and CAMS (`cv.cross_validate_also_on`, one fit per fold).

---

## D-066 · 2026-12-01 · MLflow on the owner's PC, and the model pointer (#23, settles OQ-2)

- **Decision (owner's choices, 2026-12-01, the recommended options):**
  1. **Tracking:** MLflow with a local SQLite store on the owner's PC (`data/mlflow/`,
     gitignored), model files in the private bucket under `models/mlflow/`, and a command that
     backs the store up to `models/mlflow/backup/` (a versioned prefix, so every copy is kept).
     MLflow is a `dev` dependency: training runs on the owner's PC (INTENT), and the daily job's
     and the watchdog's requirements never include it (D-040, D-041).
  2. **Promotion** writes `models/production.json` to the private bucket: the model file's key,
     its SHA-256, the feature version it was trained on, the variant, the MLflow run and the
     UTC time. Only the promotion command on the owner's PC writes it, a dry run unless
     `--apply`.
  3. **The daily run reads the pointer every morning, from now on:**
     - no pointer: persistence, as before (the record already names its method);
     - a pointer: its format, its feature version and the model file's SHA-256 are checked;
       any failure refuses the run (a `ReportableError`, no record, the run fails and alerts);
     - a valid pointer before T23 wires model forecasts in is refused too, so a promotion is
       never silently ignored;
     - from T23 a setting makes a missing pointer a refusal as well, so a pointer that goes
       missing is never quietly replaced by persistence.
- **Facts (official pages read 2026-12-01):**
  - DagsHub's free Individual plan: up to 100 tracked experiments in private repositories,
    unlimited only for public ones (dagshub.com/pricing). Six variants x six folds is 36 runs
    before any tuning, and a public repository would publish every run and model file.
  - Databricks Free Edition: non-commercial use only; a fair-usage quota with no numbers, past
    which compute stops for the day or month; inactive accounts may be deleted; the page doesn't
    say whether a PC's MLflow client can log to it
    (docs.databricks.com/aws/en/getting-started/free-edition-limitations, updated 2026-11-16).
  - MLflow 3.18.0 was released 2026-11-03 (PyPI), older than the 7-day wait (D-056, D-063).
- **Why:** no new account, token or quota; nothing published; and the daily forecast never
  needs MLflow, which is the usual split between tracking and serving. Wiring the check in now
  puts it on the real path weeks before the first promotion.
- **Alternatives (offered, not chosen):** DagsHub, or Databricks Free Edition, for tracking;
  build the pointer check now and wire it into the daily run at T23.
- **Status:** Active. 2026-12-01. Settles OQ-2.
  *2026-12-01 (T17, #23), as built:* `forecast/pointer.py` (the checks), `training/registry.py`
  (promotion and the backup), `training/tracking.py` (experiment `pm25-cv`); the setting of
  point 3 is `MODEL_REQUIRED` (`config.py`, false until T23). MLflow 3.18.0 needed D-067 in
  tests. A real check from the owner's PC (owner's OK) logged one run with its file under
  `models/mlflow/` and backed the store up; `models/production.json` stays absent. The run
  role's write access on `models/` is #158.
  *2026-12-07 (#212):* point 3's refusal of a valid pointer ends: a promoted model forecasts,
  with persistence beside it (D-084). Two refusals join the list: a model file that won't
  load, and a pointer `method` that differs from the file's model.

---

## D-067 · 2026-12-01 · One SQLAlchemy warning from MLflow is ignored in tests until its fix ships (#23)

- **Decision (owner's choice, 2026-12-01, the recommended option):** pytest still turns every
  warning into a failure, except SQLAlchemy's `SADeprecationWarning` whose message starts "The
  ``noload`` loader strategy is deprecated" (`pyproject.toml`, `filterwarnings`). It's scoped by
  that exact message and type, not by module: SQLAlchemy raises it from its own mapper set-up,
  so a module filter on `mlflow` doesn't match (tried 2026-12-01). Two tests keep the exception
  from spreading: none of our own code uses `noload`, so only someone else's code can raise it;
  and once an MLflow release newer than 3.18.0 is installed, a test fails until this filter is
  removed and checked.
- **Facts (2026-12-01):** MLflow 3.18.0 declares SQLAlchemy `>=1.4.0,<3` but maps
  `SqlMCPAccessEndpoint.resolved_version_rel` with `lazy="noload"`, which SQLAlchemy 2.1
  deprecates; under `error` the first MLflow store fails to open. MLflow issue #27466; fix
  #27467 merged 2026-11-05, a day after 3.18.0 (2026-11-04), so no release has it. SQLAlchemy
  2.1.9 also runs Prefect in the daily job (`requirements/prefect-run.txt`). We don't use
  MLflow's MCP access endpoints.
- **Why:** a code we don't own, scoped exactly (D-029's rule), with a test that ends the
  exception; the daily job's dependencies stay as they are.
- **Alternatives (offered, not chosen):** cap SQLAlchemy below 2.1 for the whole project (it
  would also move the daily job's Prefect from 2.1.9 to 2.0.58); an older MLflow.
- **Status:** Active, temporary. 2026-12-01. Ends when an MLflow release includes #27467.
  *2026-12-08 (#232, D-086):* six more test-only filters, for Evidently's dependencies, follow
  the same rule (each scoped to the third-party module raising it); the test lists all seven.
  *Ended 2026-12-30 (#383):* MLflow 3.19.0 has the fix (no `noload` left in its code); the filter
  and its two tests are removed, and the suite passes without them.

---

## D-068 · 2026-12-02 · Tests that build a real MLflow store run in their own CI job (#23)

- **Decision (owner's choice, 2026-12-02, the recommended option):** tests that need a real
  MLflow SQLite store carry the `mlflow` marker. The core suite leaves them out (`addopts`:
  `not slow and not live and not mlflow`), so they don't count against D-046's 75 s; CI's job
  "MLflow tests" runs them on every PR (`uv run pytest -m mlflow -n 0`); mutmut keeps them
  (its own `-m`, after `addopts`, wins). A test using `mlflow_template` without the marker stops
  collection (`tests/conftest.py`), so none slips back into the core suite. The cheap tracking
  tests (the store's homes, the missing folders) stay in the core suite.
- **Facts (2026-12-02, Linux in WSL, coverage on, as CI):** building a store runs about 80
  Alembic migration steps, about 10.5 s; with one store per run under a file lock, one worker
  builds it and another waits, so `main` 54.9 s became 65.2 s. On CI the branch took 82.4 s
  and then 81.4 s (`main` after T16: 55.8 s). Branch coverage on Python 3.12 rules out
  coverage's faster `sysmon` core.
- **Why:** the usual split between fast unit tests and slower integration tests: the core
  loop stays fast, and the real store is still checked on every PR, not mocked.
- **Alternatives (offered, not chosen):** commit a ready-built empty store (fastest, but a
  person must rebuild it whenever MLflow changes its schema, which would stall the weekly lock
  PR); one combined test kept in the core suite (still about 3 to 10 s, and CI's own timing
  varies by up to 30 s).
- **Status:** Active. 2026-12-02. *2026-12-04 UTC:* `MLflow tests` is now a required check
  on `main` (the `protect-main` ruleset), with `LSTM tests` (D-075); before, a red run here
  could merge.

---

## D-069 · 2026-12-02 · Test groups: keep them, and wait for xdist's release (#160)

- **Decision (owner's choice, 2026-12-02, the recommended option):** keep `--dist loadgroup`
  and the hook that puts every `daily` test in the `prefect` group, and take pytest-xdist's
  fix when a release carries it, by the usual 7-day lock (D-056). No workaround of our own,
  no pin on pytest. The check is `test_a_group_runs_on_one_worker`: twelve tests in one group,
  two workers, all must run on one. It is a strict xfail that accepts only its own
  `GroupSplitError`, so the release turns CI red on purpose (the mark then comes off) and any
  other breakage fails at once. It replaces #159's xfail, which checked for an `@prefect`
  suffix on the node ID: the fix keeps IDs plain, so that check could never have passed.
- **Facts (2026-12-02):** pytest 9.2 with xdist 3.8.0 (the latest release, 2025-07-01) spread
  one group's twelve tests over both workers. Upstream fixed it in PR #1388 (merged
  2026-10-07, closes #1386), not yet released; #1407 asks for the release. Prefect costs about
  2.5 s to import per worker; working groups would save up to about 7.5 s of CPU, roughly
  1.5 to 2 s of wall time on 4 workers (estimated, not measured: running the unreleased
  commit here was declined). The new check costs about 2 s of one worker.
- **Alternatives (offered, not chosen):** drop grouping and its hook (simplest, gives up the
  saving); pin pytest below 9.2 (holds back the test runner for about 2 s).
- **Upstream report:** existing reports linked (#1386, #1407); nothing posted by us.
- **Status:** Active. 2026-12-02. Refines D-035.
  *2026-12-08 (D-085):* the suite distributes with `loadfile` meanwhile; the hook and the
  strict xfail stay, and a release that applies groups means measuring the modes again.
  *2026-12-09 (#160, owner's choice, the recommended option):* keep waiting. pytest-xdist
  3.8.0 is still the latest release and the release request (pytest-dev/pytest-xdist#1407) is
  open; groups don't apply under `loadfile` either, so nothing waits on them meanwhile.
  *2026-12-16:* pytest-xdist 3.9.0 (PyPI, 2026-12-11) lists the fix (#1386); D-056's wait lets
  it into the lock from 2026-12-18. #160 moved to milestone D at the cut line; its D-entry
  choosing the fix comes with that lock.
  *Superseded 2026-12-18 (#160, D-120):* 3.9.0 locked and groups proved to work; measured 4.3 s
  slower than `loadfile`, so the group and its check were removed.

---

## D-070 · 2026-12-02 · CI's suite limit: 135 s, after calibration failed its test (#163)

- **Decision (owner's choice, 2026-12-02, the recommended option):** CI fails the core test
  step past **135 s** (`SUITE_BUDGET_S`), D-046's own rule applied to the slowest run now seen:
  1.45 × 93.2 s (#162, 2026-12-01). The plugin is unchanged.
- **Why not calibration (the owner's first choice, option 1 on #163):** the rule, fixed before
  any numbers, was that the suite's time divided by a probe's stays within ±10% across every
  CPU model. A first batch (10 runs, 4 models) put a pandas probe at ±7.0% (picked as the best
  of five). A second batch of 12 fresh runs, with that probe and the rule fixed beforehand,
  put it at ±13.5% on 6 models (the Intel Xeon 6973P-C and 6975P-C run pandas relatively
  slowly). Over all 22 runs no probe held: a mixed Python and pandas probe came closest at
  ±10.6%. Calibration still narrows the spread (suite alone 1.85×; calibrated about 1.24×),
  but widening the rule after the results was declined.
- **Facts:** across every CI run timed on 2026-12-01/02 (#163's 12 on 12-01, these 22, and
  the PR runs before them), the core step took 43.6 to 93.2 s, all tests passing. Proved
  locally: the unchanged suite passes with the limit (40.6 s); a planted test sleeping 140 s
  fails it ("the run took 170.0 s, over its budget of 135 s"), exit code 1. Per-run data: the
  journal for 2026-12-02.
- **Cost:** on a fast runner (about 45 s) the suite could roughly triple before this fails.
  The 30 s goal on the owner's PC (D-035, D-057) stays the main guard against creep.
- **Alternatives (offered, not chosen):** calibrate with the mixed probe and a wider margin;
  a third batch for the mixed probe; a limit per CPU model (offered on #163 before).
- **Status:** Active. 2026-12-02. Refines D-046.
  *2026-12-09 UTC:* its headroom is #246's question. `main`'s core step took 73 to 129 s on CI
  across the last five merges (the same tests ran in both 73 s and 117 s), and #245 went over
  twice (142 s, 147 s) before a fixture fix brought it to 97.5 s. The limit is unchanged.
  *Superseded 2026-12-09 UTC by D-090 (#246):* the same rule on seven measured runs, 213 s.

---

## D-071 · 2026-12-02 · A test worker per logical CPU, and a 35 s goal (#154)

- **Decision (owner's choice, 2026-12-02, the recommended option; 35 s over 40 s, also
  recommended):** the core suite runs with `-n auto`, one worker per logical CPU: 12 on the
  owner's PC (Ryzen 5 3600, 6 cores), 4 on CI's 4-vCPU runners as before. The goal (D-035,
  D-057) becomes the median of three quiet runs under **35 s** on the owner's PC. It is checked
  by hand; CI's hard limit stays D-070's 135 s. `test_the_suite_runs_one_worker_per_logical_cpu`
  pins the setting.
- **Facts (2026-12-02, owner's PC; each comparison interleaved, three rounds):**
  - 4 workers: median 35.8 s (30 s goal missed; 33.0 s on 12-01). 116.9 s of test time summed
    over 1,232 tests: the property tests about 35 s (pandas' fixed 3 to 5 ms per `groupby` on
    small frames), moto setup about 20 s over five files (mostly once per worker, such as about
    0.9 s for moto's first SecureString write), `test_daily_job.py` 12 s, one storage test
    3.7 s (1,005 objects past S3's page). Collection about 3.6 s per worker.
  - Workers: 4 about 36.3 s, 6 about 32.0, 8 about 30.8, 10 to 12 and `auto` about 30.5 to
    31.5 (the floor is each worker's fixed start-up). D-046's "6 no better than 4" no longer
    holds for this suite.
  - Modes on 4 workers: `loadgroup` 35.8 s, `loadfile` 37.9, `load` 42.4: `loadgroup` stays,
    although its groups are ignored (D-069), its scheduler orders work better here.
  - Slow tests first (the property files): no gain on 4 workers or on `auto`.
  - With `auto`, three quiet runs (load 12 % before, 6 % after): 30.06, 30.91, 31.36 s, median
    **30.9 s**. With Firefox busy (65 % load) the same took 38 to 41 s: "quiet" matters.
- **Why:** the gain is measured and costs nothing on CI; no test is weakened. The goal keeps
  about 13 % headroom so creep shows within a task or two.
- **Alternatives (offered, not chosen):** keep 4 workers and raise the goal; keep cutting 1 to
  2 s at a time through production-code rewrites (each needing a mutmut re-run); a 40 s goal.
- **Status:** Active. 2026-12-02. Refines D-035 and D-046 (the worker count), D-057 (the goal).
  *Refined 2026-12-05 (D-079):* the goal is 43 s, by this entry's own headroom rule (#184).
  *Refined 2026-12-08 (D-085):* the suite distributes with `loadfile`; the goal is 50 s.

---

## D-072 · 2026-12-02 · Ridge and RF: nested tuning in time, the grids, sklearn untyped (#24)

- **Decision (owner's choices, 2026-12-02, before any CV result; the recommended options):**
  1. **Tuning is nested in time.** For each validation year Y (2019–2024), each setting is
     scored on the three years before Y (Y−3, Y−2, Y−1), each trained on every year before it
     with D-065's gap day. The setting with the lowest mean MAE over those three is refitted on
     all years before Y and scored on Y; that score is the model's CV result for Y. On an
     exact tie, the more regularised setting wins (larger alpha; larger leaf, then fewer
     features). Y's own rows never help choose its setting.
  2. **Ridge's grid:** alpha from 0.001 to 1,000 in half-decade steps, 13 values.
  3. **RF's grid:** 300 trees (fixed: more trees only smooth the average); min rows per leaf
     1, 3, 5, 10, 20; features per split 0.33, 0.5, 0.75, 1.0: 20 settings. Seed fixed.
  4. **mypy treats `sklearn` imports as untyped** (`ignore_missing_imports` for `sklearn.*`
     only): scikit-learn ships no types, and the one stub package on PyPI is unofficial
     (scikit-learn-stubs 0.0.3, one maintainer, last upload 2025-08-28). Our own code stays
     strict: D-029's scoping exception, for code we don't own.
- **Facts (2026-12-02, owner's PC, Ryzen 5 3600, 12 logical CPUs; timings only, no score
  computed):** the largest fold (2009–2023 to 2024) has 41,661 training rows and 3,660 rows to
  forecast. One fit and forecast: Ridge 0.18 s; RF with 300 trees, leaf 5, features 0.5,
  10.2 s; leaf 1, features 1.0, 25.6 s. Estimate for the nested search: Ridge under a minute,
  RF about 1.5 h, inside D-010's 6 h.
- **Why:** with flat tuning the CV score is the best of many tries on the same years, which
  flatters models with bigger grids and tilts D-010's comparison toward them. Nested tuning
  costs about three times the compute and keeps each year's score unseen when its setting is
  chosen. The grids span where these models usually land, with the far ends included so a
  winner at the edge shows.
- **Alternatives (offered, not chosen):** flat tuning on the six folds (about 25 min for RF);
  a bigger RF grid with 500 trees and a depth limit (about 120 settings, 8 to 10 h, over
  D-010's budget); a smaller one (6 settings); the unofficial stubs.
- **Status:** Active. 2026-12-02. Applies D-010 (budget, selection) and D-065 (folds, gap day).
  *2026-12-03 UTC (T18), as built and run:* `training/run_models.py`; Ridge 40 s and RF
  48 min on the owner's PC (the estimate was about 1.5 h); results and the reproduction on #24
  and in the journal (2026-12-02, evening). RF chose the grid's smallest features-per-split
  value (0.33) in four of six years: kept, reported as a limitation (D-010).

---

## D-073 · 2026-12-02 · D-010's tie uses the paired standard error (#24)

- **Decision (owner's choice, 2026-12-02, before any Ridge or RF CV result; the recommended
  option):** D-010's "within one standard error" means the **paired** standard error. For a
  simpler model S and the model B with the lowest mean CV MAE, take their MAE differences year by
  year (S − B, matched on the fold's year, both scored on the same six folds); S ties B when the
  mean difference is at most the standard error of those differences (sample standard deviation
  over the square root of the number of folds). The order of simplicity and everything else in
  D-010 is unchanged. Each model's own mean ± standard error (the same arithmetic on its own
  yearly MAEs) is still logged and reported, as a description only.
- **Facts:** D-010 says "within one standard error" without saying of what. The yearly MAEs
  swing with each year's difficulty (a smoke year is hard for every model), and that swing is
  shared by all models. A made-up example, given to the owner with the question: A scores 2.1,
  2.4, 3.9, 2.2, 2.0, 2.6; B scores 0.15 worse every year. A's own SE is about 0.29, so the
  per-model rule calls B a tie although it lost every year; the paired SE is 0, so A wins.
- **Why:** the models are scored on the same years, so comparing them year by year removes the
  swing they share and leaves the doubt about which one is better. The per-model rule would let
  the simplest model win most comparisons, whatever the gap.
- **Alternatives (offered, not chosen):** the classic one-standard-error rule, with the best
  model's own SE.
- **Built:** `training/selection.py` (`mean_se`, `paired`); `training/run_models.py` logs each
  model's yearly MAEs, from which T23 applies the rule.
- **Status:** Active. 2026-12-02. Refines D-010 (defines a term, changes no rule).

---

## D-074 · 2026-12-03 · XGBoost and LightGBM: matched grids, codes, no row sampling (#25)

- **Decision (owner's choices, 2026-12-03, before any XGBoost or LightGBM CV result; the
  recommended options):**
  1. **The monitor is a number code, as RF's** (-1 when unseen in training), not either
     library's own category handling.
  2. **The number of trees is a setting in the grid,** tuned by D-072's nested tuning; no early
     stopping. Learning rate fixed at 0.05.
  3. **The grids, matched, 27 settings each,** most regularised first (ties go to the first,
     as D-072):
     - XGBoost (`tree_method="hist"`, level-wise): `max_depth` 3, 5, 7 ×
       `min_child_weight` 50, 20, 5 × `n_estimators` 150, 500, 1,500;
     - LightGBM (leaf-wise, `max_depth=-1`): `num_leaves` 8, 32, 128 (the same leaf maximums)
       × `min_data_in_leaf` 50, 20, 5 × `n_estimators` 150, 500, 1,500;
     - both: 80% of the columns per tree, **no row sampling**, the seed fixed, every core;
       LightGBM also `deterministic=True`, `force_row_wise=True`.
  4. **`xgboost-cpu`, not `xgboost`,** as a dev dependency (the daily run doesn't install it,
     like scikit-learn): the same project, version and import, built without GPU support.
- **Facts (2026-12-03, owner's PC, 12 logical CPUs; timings only, no score computed):**
  - The largest fold (2009–2023 to 2024): 41,661 training rows, 3,660 to forecast. One fit and
    forecast at 1,500 trees: XGBoost depth 3, 5, 7: 1.96, 3.02, 5.07 s; LightGBM 8, 32, 128
    leaves: 1.71, 3.56, 9.20 s. Estimate for the nested search: about 10–20 min per model.
  - XGBoost 3.4.1's `subsample` < 1 changed forecasts with the CPU thread count (up to 0.87 on
    a synthetic set; identical without it, and with column sampling only). LightGBM, with or
    without bagging, matched across thread counts.
  - XGBoost's own category handling fails on a monitor unseen in training unless its
    categories are first narrowed to the training set; LightGBM's sends an unseen one to an
    arbitrary side. Monitor 040213015 starts in 2016, so it is unseen in the 2019 fold's tuning.
  - `xgboost` 3.4.1 on Linux pulls `nvidia-nccl-cu13` (a 207 MB wheel) and is a 57.6 MB wheel
    itself; `xgboost-cpu` 3.4.1 is 5.8 MB (Linux) and 2.2 MB (Windows), with no GPU package.
- **Why:**
  1. One preparation and one tested unseen-monitor path for all three tree models, so they
     differ only in the model.
  2. The nested tuning already picks settings on earlier years. Early stopping would need a
     third split of every training window, and each fit would lose a year of rows.
  3. The learning rate and the tree count largely trade off (half the rate needs about twice
     the trees). One small rate with a wide range of trees covers rate × trees from 7.5 to 75
     with fewer settings than tuning both. Matched sizes keep the comparison about how each
     model grows its trees. Nested tuning means a bigger grid costs time, not fairness.
  4. Row sampling would make a rerun depend on the machine's cores. Leaving it out of both
     keeps them matched.
- **Alternatives (offered, not chosen):** each library's category handling; early stopping on
  each fit's last training year (up to 3,000 trees); learning rates 0.02, 0.05, 0.1 × trees
  300, 1,000 (54 settings each); trees 300, 1,000 only (18 settings each).
- **Status:** Active. 2026-12-03. Applies D-010 and D-072 to T19; the grids are posted on #25.
  *2026-12-03 UTC (T19), as built and run (`e2d3358`):* XGBoost 534 s, LightGBM 885 s on the
  owner's PC (the estimate was 10–20 min each); a full rerun of each gave byte-identical
  reports and inner scores. XGBoost chose the grid's deepest trees (depth 7) in three of six
  years, and LightGBM its most trees (1,500, at 8 leaves) in 2019 and 2020: kept, reported as
  limitations (D-010).

## D-075 · 2026-12-03 · The LSTM: PyTorch on CPU, windows of inputs, a 3×3 grid, six-wide (#26)

- **Decision (owner's choices, 2026-12-03, before any LSTM CV result; the recommended options):**
  1. **PyTorch, from its CPU-only index for `torch` alone,** a dev dependency (the daily run
     doesn't install it).
  2. **A window is the monitor's last N days of inputs,** its own day last, read from every
     day's features with no label in them: early-January windows hold the gap day's inputs, as
     the live run's would. A window never reads a later day; days before a monitor's first are
     zeros with a "padded" flag. A new property guards it: no later input and no label from the
     gap day on moves a forecast, an inner score or the choice.
  3. **One shared model, with Ridge's preparation** (`models.prepared`): blanks filled with the
     training median and flagged, numbers scaled, the monitor and the day of week one-hot (an
     unseen monitor: none), fitted on the rows being trained on.
  4. **The grid, 9 settings, simplest first** (ties go to the first, as D-072): window 7, 14,
     28 days × hidden size 16, 32, 64.
  5. **Fixed training:** the latest year of the training rows decides when to stop (up to 100
     passes, stop after 10 without a lower MAE there), then a fresh model is refitted on all
     the training rows for the best pass count; Adam at 0.001, batches of 256, one LSTM layer,
     dropout 0.2 on its last output, squared-error loss (as the trees), seed 20261202, one
     thread, PyTorch's deterministic mode.
  6. **Six fits side by side,** each in its own process on one thread (`Tuned(workers=6)`); a
     fit's result doesn't depend on where it runs.
- **Added while building (agent's, following the above; owner to review):**
  - **The label is scaled too** (mean 0, spread 1 on the rows trained on; forecasts scaled
    back). Unscaled, a test LSTM's forecasts stayed near 0 against labels near 20 after 40
    passes: it spent its passes climbing to the label's level.
  - **The LSTM's tests carry the `lstm` marker** and run in their own CI job, as MLflow's do
    (D-068): `torch` costs 4.6 s per import, paid by each test worker that loads it, and the
    core suite is 0.3 s under D-071's goal (#178). `tests/lstm_guard.py` fails any other test
    that loads `torch`. mutmut keeps them (its own `-m`).
- **Facts (2026-12-03, owner's PC: 6 cores, 12 logical CPUs, 32 GB; times only, no score):**
  - `torch` 2.15.0 (2026-10-28): on PyPI, Linux, a 539 MB wheel plus four NVIDIA packages; on
    PyTorch's CPU index 210 MB (Linux), 127 MB (Windows). The index publishes upload times, so
    D-063's 7-day wait applies; the lock holds no NVIDIA package.
  - The feature table has one row per monitor per day, no day missing (10 monitors,
    2009–2024); every 2019–2024 scored row has a full 28-day window.
  - The largest fold (41,651 training rows, 42 inputs per day): one pass 0.6 s (window 14,
    hidden 16) to 2.3 s (window 28, hidden 64) on 6 threads. Early stopping (train 2009–2022,
    stop on 2023): best pass 24 to 31, ending 10 later; 28 to 199 s per fit on one thread.
  - Seeded fits repeat bit for bit on the same thread count; across 1, 2, 6 and 12 threads
    they differ by at most 6e-8. One thread spends a third of the CPU time of six for the same
    fit (2.1 s against 6.1 s).
  - Estimate for the nested search: about 5 CPU-hours (D-010's cap: 6 h), about 1 h wall
    six-wide.
- **Why:**
  1. The `xgboost-cpu` reasoning of D-074: no GPU code to download on every cold CI cache.
     Writing the training loop ourselves keeps the thread count, the determinism switch and
     the batch order in our hands.
  2. The CV then tests the model the daily run would use. D-008 is about labels: inputs dated
     up to a row's day were known when it was forecast.
  3. One tested preparation instead of two; with ten monitors, one-hot needs no unknown slot.
  4. A 7-day window re-reads what the table already summarises (D-1 to D-3 and 7-day means):
     it is the baseline that shows whether longer memory helps. The grid fits the time cap.
  5. Early stopping chooses how long to train at a fixed rate, as the tree count does in
     D-074. The refit lets each forecast's model learn from the year just before it.
  6. Same results as one process, about 1 h per search instead of 2 to 5, and the least CPU.
- **Alternatives (offered, not chosen):** PyTorch from PyPI; Keras on TensorFlow; Keras 3 on
  PyTorch; windows stopped at the gap day; short windows dropped instead of padded; past labels
  in the window; a learned monitor embedding; a model per monitor; dropout 0 or 0.3 in the grid
  (18 settings); window 14, 28 × hidden 16, 64 (4); windows 14, 28, 56 (9); no refit after
  stopping; absolute-error loss; one fit at a time on 6 threads, or on 1.
- **Status:** Active. 2026-12-03. Applies D-010 and D-072 to T20; the grid is posted on #26.
  *2026-12-03 UTC (T20), as built and run (`21517d3`):* one fit of the costliest setting
  (window 28, hidden 64) on the largest fold took 147 s on one thread (best pass 8, stopped
  after 18; the scaled label settles sooner than the unscaled prototype's 24–31). The full
  search: 2,471 s wall, 10,278 CPU seconds (2.9 CPU-hours, under D-010's 6 h); a rerun gave
  byte-identical reports and inner scores (162), the JSON equal but for its run times. The
  7-day window was chosen in five of six years; 2021 chose the grid's corner (window 28,
  hidden 64), and 2019 and 2020 its widest memory at 7 days (64): kept, reported as
  limitations (D-010).
  *2026-12-03 (owner's review):* both additions above kept, and a third, found by mutmut:
  a stopping year with no finite error (blank labels, or training diverged) is refused with
  `NoFiniteErrorError` instead of a fallback to the pass cap; before, it refitted for 0 passes,
  an untrained net. The `LSTM tests` CI job is to be a required check on `main` (the owner sets
  it after the PR's first run).
  *2026-12-04 UTC:* merged in #182; `LSTM tests` and `MLflow tests` added to `protect-main`'s
  required checks (owner's OK; the other rules unchanged, compared before and after).

---

## D-076 · 2026-12-03 · The TCN: our own on D-075's harness, one filter per block, 3×3 (#27)

- **Decision (owner's choices, 2026-12-03, before any TCN CV result; the recommended options):**
  1. **Our own TCN on PyTorch's `Conv1d`, inside D-075's harness:** the same windows, Ridge's
     preparation, label scaling, early stopping then a refit, seed, one thread, six fits side
     by side. Only the network differs from the LSTM's.
  2. **One causal dilated filter layer per block** (kernel 3; ReLU; a shortcut adding the
     block's input, through a 1×1 filter where the widths differ). Dilations 1, 2, 4, 8 up to
     the window: 2 blocks reach 7 days, 3 reach 15, 4 reach 31, so the reach covers each
     window. A filter at a day reads only that day and earlier ones (zeros pad the start).
  3. **The grid, 9 settings, simplest first** (ties go to the first, as D-072): window 7, 14,
     28 days (the LSTM's) × 8, 16, 32 channels.
  4. **Every untuned setting as the LSTM's (D-075 decision 5),** with dropout 0.2 **once,
     on the last day's output before the head**, where the LSTM has it; none inside blocks.
- **Facts (2026-12-03, owner's PC; random values at the largest fold's size, 41,651 rows ×
  43 values per day, one thread; seconds per training pass, no score):**
  - One filter per block: 0.65 to 2.04 s at 8 channels, 0.85 to 3.02 s at 16, 1.08 to 5.32 s
    at 32, 1.93 to 11.38 s at 64 (window 7 to 28). The LSTM on the same terms: 0.49 to 5.36 s.
  - The 9-setting grids' sums of one pass each: the LSTM's 16.5 s; channels 8/16/32 18.5 s
    (1.12×), 16/32/64 33.1 s (2.01×). Scaled by the LSTM's 2.86 CPU-hours (D-075's Status),
    if the passes match: about 3.2 and 5.7 CPU-hours. Two filters per block cost about twice
    one (5.39 to 22.60 s at window 28).
  - Packages: `pytorch-tcn` 1.2.3 (needs torch, last release 2025-04-07); `keras-tcn` 3.5.7
    needs TensorFlow; `darts` 0.48.1 is a forecasting framework.
- **Why:**
  1. The comparison D-010 asks for (two deep-learning architectures) is fairest when only the
     network differs; no package unreleased for 20 months, and every D-075 test keeps guarding
     the harness.
  2. One filter per block makes the reach equal each window: no day of it unseen, none past
     it reading only padding, at half the cost of two.
  3. 3.2 CPU-hours leaves room under D-010's 6 if the TCN trains longer than the LSTM; 8 to 32
     channels span about the LSTM's sizes (32 channels, 28 days: about 15,000 weights; the
     LSTM's hidden 32: 9,600, hidden 64: 27,000).
  4. The untuned settings were fixed in D-075 before any LSTM result, so copying them favours
     neither model, and early stopping sets each fit's length. Dropout in every block would
     give the TCN 2 to 4 doses to the LSTM's one (the owner asked whether copying was fair).
- **Alternatives (offered, not chosen):** the `pytorch-tcn` package; two filter layers per
  block (reach 13, 29, 61 days; about 10 CPU-hours at the chosen grid); channels 16, 32, 64
  (about 5.7 CPU-hours); a 14-day window only × 8, 16, 32, 64 channels (about 1.7 CPU-hours);
  tuning dropout too (18 settings, about 6.4 CPU-hours); dropout in every block, or in both
  places.
- **Status:** Active. 2026-12-03. Applies D-010, D-072 and D-075 to T21; first on the cut line
  (D-014, 2026-12-16).
  *2026-12-04 UTC (T21), as built and run (`4f63fa1`):* the LSTM and the TCN share one
  harness (`SequenceForecaster`); `main`'s code and this commit give byte-identical LSTM
  forecasts. The TCN's tests carry the `lstm` marker (now "the torch tests"), so the `LSTM
  tests` job runs both. One fit of the costliest setting (window 28, 32 channels) on the
  largest fold: 157 s, 154 CPU seconds, best pass 16, stopped after 26 (the LSTM's costliest:
  146 CPU seconds). The full search: 1,809 s wall, 7,544 CPU seconds (2.1 CPU-hours, under
  D-010's 6); a rerun gave byte-identical reports and inner scores (162), the JSON equal but
  for its run times. Windows of 14 days were chosen for 2019–2022 and 28 for 2023–2024; 2021
  and 2022 chose the grid's widest (32 channels): kept, reported as limitations (D-010).

---

## D-077 · 2026-12-04 · Skew: monthly folds in 2024, three scores, the full AirNow overlap (#28)

- **Decision (owner's choices, 2026-12-04, before any T22 result; each the recommended one):**
  1. **Folds for the forecasts-only variant (D-007):** six expanding monthly folds inside 2024,
     validating July to December. Fold *m* trains on target days from 2024-01-20 (the GFS
     archive's first day) to the day before the last day of the month before *m*, and
     validates on all of month *m*: D-008's rules (expanding window, 1-day gap, validate
     forward) at month scale. No 2025 day is read.
  2. **Three scores per fold, on the same validation rows:** **A** (the main approach: trained
     on ERA5 from 2009-01-01 to the fold's cut-off) scored with ERA5 inputs and with GFS
     inputs, and **B** (the variant: trained on GFS inputs from 2024-01-20 to the cut-off)
     scored with GFS inputs. GFS inputs follow D-051's lead rule (`_previous_day3` for every
     hour of D+1). A's two scores give the cost of forecast weather on one model; B against A
     shows whether training on forecasts would have helped, with B's much shorter history
     named as part of that gap. B stays ineligible for the headline (D-010).
  3. **The AirNow-vs-AQS gap (D-004):** every day both exist inside the development period,
     2019-05-28 (AirNow's first hourly file) to 2024-12-31, at the training monitors. Each side's
     day uses the label's rule (co-located instruments averaged per hour, at least 18 hours;
     D-032, D-062); reported as the mean absolute and the mean signed gap (AirNow minus AQS) to
     `results.json`. A 2-day fetch is timed before the full download.
  4. **One model and setting for A and B:** XGBoost (the lower mean CV MAE of the two GBMs,
     D-010's rule: 2.355 against LightGBM's 2.359, ± 0.047 each) with the setting its 2024 fold
     chose (grid place 16: `max_depth` 5, `min_child_weight` 5, 500 trees), fixed, no tuning.
- **Facts (2026-12-04):** the GFS archive starts 2024-01-20 (`weather/bulk.py`); the
  development feature table is ERA5-only (`data/features/dev-2009-2024.parquet`), so B and A's
  GFS scores need a 2024 table built from `gfs_archive`. AirNow's hourly files carry `AQSID`
  and need no key (D-004). About 2,040 overlap days, 24 files each.
- **Why:**
  1. Monthly folds keep D-008's rules and give six fold-to-fold scores, as the main CV has,
     covering July's fireworks and early winter.
  2. Only declared models are trained (D-010); A scored on both inputs isolates the weather
     error without a new variant.
  3. The full overlap covers every season and the smoke years; the gap is quoted as "the" gap.
  4. Fixing the setting makes the training data the only difference between A and B, as #28
     asks ("the best GBM config is reused").
- **Alternatives (offered, not chosen):** one H1→H2 split; two quarterly folds; a short-history
  ERA5 model C to isolate the weather source (a new variant after CV results, against D-010);
  B against the main CV's 2024 fold as it stands; the gap on 2024 only, or on July to December
  2024 only; XGBoost's most-chosen setting; re-tuning B inside 2024.
- **Status:** Active. 2026-12-04. Applies D-004, D-007, D-008, D-010 and D-051 to T22.
  *2026-12-04 (T22, the download built):* AirNow's files changed `ValidDate` from `mm/dd/yy`
  to `mm/dd/yyyy` at 2021-10-12 01 UTC (one format per file; a quarterly survey of 25 files
  and a search for the switch). The parser takes exactly those two, one per file, and refuses
  any other shape. The first file is 2019-05-28 15 UTC, so Phoenix's 2019-05-28 has at most 16
  hours and fails the daily rule; it stays in the period, its 8 missing files counted. A 2-day
  timing run: 0.30 s a file at a 0.25 s pace, so the full overlap is about 4 hours.
  *2026-12-04 (T22, the GFS table built):* `features.history --weather gfs_archive`, the same
  builder on the archived GFS rows (each available 18 h after its run, D-051): 3,470 rows (10
  monitors x 347 days, 2024-01-20 to 2024-12-31), every PM2.5, calendar and monitor column
  identical to the ERA5 table's on the same rows, all 10 weather columns different. The
  archive's first 36 hours are blank, so 2024-01-20 has no weather and 2024-01-21 no rain
  total; they stay in B's training as blank cells (D-065's exam rows need only a label and
  `pm_mean_d1`; XGBoost takes blanks). The full AirNow download ran at about 0.6 s a file
  (about 8 hours), slower than its timing run.
  *Refined 2026-12-04 (owner's choices, before any T22 result; each the recommended one):*
  `results.json`'s `skew.weather_forecast_vs_observed_mae_gap` is A on GFS minus A on ERA5,
  the mean of the six per-fold differences (`selection.paired`), the bottom-line page's
  "forecast weather costs" exactly; B minus A on GFS is reported beside it as a second, named
  figure, not that key. T22 writes its figures to `data/reports/skew/` and an MLflow run;
  #79's single writer copies them into `results.json`, so T22's `results.json` box is ticked
  when #79 lands. Offered, not chosen: B minus A on GFS, or B minus A on ERA5, as the key;
  T22 writing the two keys itself; building #79's writer inside T22.
  *2026-12-04 (T22, the weather skew run, `d02e12e`):* the harness first reproduced T19's
  2024 XGBoost fold MAE exactly; then 26 to 34 s for the six folds (1,758 exam rows, 272 to
  308 a month), MLflow `6718b17a`; a rerun (`c5bd2e58`) gave an identical report but for its
  run times. A on GFS minus A on ERA5: 0.117 ± 0.062 (SE); B minus A on GFS: 0.364 ± 0.232.
  Mean MAE: persistence 3.525, A on ERA5 2.599, A on GFS 2.716, B 3.080. Report in
  `data/reports/skew/weather.json`.
  *2026-12-04 (T22, the gap built):* `training.airnow_gap` makes AirNow days with the label's
  rule and pairs them with the training labels (`run_cv.load_labels`), both raw: validation
  judges AirNow against each monitor's current instrument (`AIRNOW_METHOD`), which would
  misjudge older years, and the labels aren't validated either. It refuses an incomplete
  download (checked against the manifest, each file's sha256) and any hour outside the period.
  *2026-12-05 UTC (T22, the AirNow download and the gap run):* the download finished at 03:49
  UTC: 68 months, 471,897 rows, 49,080 files, about 8 h 50 min. The gap (27 s, every checksum
  passed): 19,421 monitor-days, 2019-05-29 to 2024-12-31; mean absolute gap 0.062 µg/m³, mean
  signed gap (AirNow minus AQS) −0.040; 365 days only in AirNow, 342 only in AQS; by year
  0.035 to 0.079. 96.5 % of monitor-days are equal to the label exactly; one monitor
  (040213015, Pinal County) has a mean gap of 0.362, the other nine 0.005 to 0.057. Report in
  `data/reports/skew/airnow.json`. **What the figure measures:** the archive's files were last
  modified about 72 h after their hour until 2021 and about 24.5 h after from 2022, so the
  archive holds AirNow as it stood a day or three later, not the first version a live run
  reads about an hour after the hour. The gap is AQS against AirNow's next-day (or third-day)
  values; any change AirNow makes in a value's first day can't be seen in this archive, so
  the live skew D-004 names may be larger. The write-up has to say which one it reports.

---

## D-078 · 2026-12-05 · D-045's bootstrap in detail: calendar-day blocks, pooled MAE (#81)

- **Decision:** the details D-045 leaves open, settled before any result:
  - **Blocks are calendar days:** the window runs from the first scored date to the last, set on
    a circle; a block is 7 consecutive calendar days, wrapping from the last day to the first.
    A day with no scored rows (a failed daily run in the live snapshot) still counts as a day
    and adds no rows. Each resample draws blocks (start day uniform) until the window's length
    is filled, cutting the last block short.
  - **The score on a resample is pooled MAE** (D-009): every monitor-day on the drawn days counts
    once, so a day with more monitors weighs more.
  - **Percentile interval** at 2.5 % and 97.5 % with numpy's default (linear) quantile; seed
    `20261205`; all of D-045's parameters live in `airwatch.evaluation.bootstrap`.
  - **An interval touching zero** is `no clear difference` (D-045: "the whole interval").
  - **Refused, never worked around:** a resample that draws no rows (a gap longer than most
    blocks), blank errors, or mismatched lengths.
- **Why:** D-045's reason for blocks is that nearby days share the same air. Counting only days
  with data would join days more than a week apart into one block across a gap, which breaks
  that reason. Pooled MAE is the headline metric (D-009), so the interval is about the same
  number the page reports.
- **Alternatives:** blocks of days with data (offered, not chosen); averaging day-level MAEs
  (not D-009's metric).
- **Status:** Active. Owner's choice of calendar days, 2026-12-05, before any result. Refines
  D-045 without changing it.

---

## D-079 · 2026-12-05 · The core suite's goal becomes 43 s (#184)

- **Decision (owner's choice, 2026-12-05, the recommended option; 43 s over 40 and 45 s):**
  the core suite's goal (D-057, D-071) is the median of three quiet runs under **43 s** on the
  owner's PC. How it is measured is unchanged (D-057: pytest's own figure, other heavy apps
  closed; D-071: a worker per logical CPU). CI's hard limit stays D-070's 135 s.
- **Facts (2026-12-05, owner's PC, #184):**
  - The PC isn't the cause. `d8eb395` (34.7 s on 12-03) and `main` timed in turns, three
    rounds, more than 30 min after boot, CPU clock 96 to 104 % of base: `d8eb395` 36.5 s,
    `main` 44.7 s. The 12-04 figure of 51.5 s was 7 to 15 min after boot.
  - The 8 s came from the 97 tests T20 to T22 added (1,303 to 1,400). #192 cut the two costly
    ones without weakening a check: the skew test's XGBoost fits on one thread (12.2 s in a full
    run, CPU contention), and the two tracking tests that load MLflow moved to the MLflow job
    (10.4 s). With #81's 27 tests (1,425 in all): 39.5 / 37.9 / 37.0 s, median **37.9 s**.
  - What's left is mostly the leakage and validation property tests (about 9 to 14 s each),
    which guard the "must never" rules: thinning them would weaken them.
- **Why:** D-071's rule applied again: about 13 % headroom over the measured median, so creep
  shows within a task or two. The suite grew with the models, not by waste; a goal it can't meet
  without weakening tests would only be ignored.
- **Alternatives (offered, not chosen):** 40 s (about 5 % headroom: one task's tests break it);
  45 s (about 19 %: creep shows later); hunting more seconds in the property tests first.
- **Status:** Active. 2026-12-05. Refines D-057 and D-071 (the goal's number only).
  *Refined 2026-12-08 (D-085):* the goal is 50 s, by the same rule, after the waste was cut.

---

## D-080 · 2026-12-05 · results.json from checksummed reports; two CV panels; two decimals (#79)

- **Decision (owner's choices, 2026-12-05, each the recommended option):**
  - **Source:** `airwatch.evaluation.results` reads the reports each step saved under
    `data/reports/` (CV, skew, the newest validation report per source) and writes
    `results/results.json` and chart 1's `results/chart_models.json`. `results.json`'s `sources`
    records each report's path and sha256, so every number traces to an exact file and a
    rebuilt report shows as a changed checksum. It runs on the owner's PC (the reports are
    gitignored; CI has no data); the written files are committed.
  - **CAMS in CV, two panels:** the variants are scored on the main CV rows (2019–2024) only, so
    chart 1 and `cv` show CAMS in its own panel with persistence and climatology on its rows
    (2022–2024, D-065), never beside the variants. #196 scores the variants on CAMS's rows,
    after which the panel gains them.
  - **Two decimals** for µg/m³ values and skill scores in `results.json` (STYLE.md § Numbers);
    the chart's data keeps full precision.
- **Also settled here:** the design counts come from the code (`run_models.MODELS`,
  `baselines.WITH_CAMS`, `split.VALIDATION_YEARS`, the bootstrap's constants). A schema
  (`evaluation/schemas/results.schema.json`) lists every key and refuses any other; the
  test-period keys (`headline`, `test_vs`) and the live keys may only be null until T27 and
  T29 widen it, so no other code path can write them (D-008, D-044). A report covering other
  CV years than `VALIDATION_YEARS` is refused as stale.
- **Why:** a number in the write-up must be the pipeline's, traceable and unable to drift
  (D-043); MLflow doesn't hold every value (validation, the AirNow gap). Comparing the variants
  with CAMS on different rows would mislead. The monitors report to 0.1 µg/m³, so a second
  decimal is already one digit spare.
- **Alternatives (offered, not chosen):** values from MLflow runs; report paths without
  checksums; re-scoring the variants before #79; dropping CAMS from CV; one or three decimals.
- **Status:** Active. 2026-12-05. Refines D-043 (who writes `results.json`) and D-044 (chart 1's
  layout until #196).
  *Refined 2026-12-05 (#196):* the CAMS panel and `cv.cams_rows` now hold the six variants
  too, scored on CAMS's rows; a variant report without them is refused.
  *Refined 2026-12-06 (#29, D-081):* `headline.model` and `headline.reason` are written from
  the CV reports by T23's rule; the rest of `headline` stays null until T27.
  *Refined 2026-12-09 (#79, D-091):* `write` also refuses a filled test-period key without
  T27's key, so widening the schema at T27 opens it to T27 alone.
  *Refined 2026-12-16 (D-112):* `test_vs` and the headline's test keys take numbers, all or
  nothing per comparison; `live` stays null until T29.
  *Refined 2026-12-16 (#376, D-119):* six more design keys from the code, and `cams_check`
  from D-052's report; a test fails while the committed design keys disagree with the code.

---

## D-081 · 2026-12-06 · D-010's rule in full: same-rank ties, and where the choice is written (#29)

- **Decision (owner's choices, 2026-12-06, made for T23 before its code; no CV number was looked
  at for them):**
  1. **The rule, step by step.** The eligible models are D-010's six (the D-007 forecasts-only
     variant never is). B is the one with the lowest mean CV MAE over the 2019–2024 folds. Every
     model *strictly* simpler than B (Ridge < RF < XGBoost = LightGBM < LSTM = TCN) that ties B
     by D-073's paired standard error is a candidate. With no candidate, B wins. Otherwise the
     candidates of the lowest rank are kept, and among them the one with the **lower mean CV
     MAE** wins. A model of B's own rank is never simpler, so B keeps its place against it.
     If two means are exactly equal, D-010's listed order decides (it can't otherwise matter).
  2. **Where it's written:** `results.json`'s `headline.model` and a new `headline.reason`,
     filled by `airwatch.evaluation.results` from the CV reports. `headline.test_mae` and
     `headline.skill_vs_persistence` stay null until T27's single test read.
- **Facts:** D-010 orders XGBoost and LightGBM equal, and LSTM and TCN equal, and doesn't say
  which wins when two of the same rank both tie B. The model's name comes from CV alone, not the
  test year, and `docs/index.md` already shows `headline.model`.
- **Why:** the lower mean is the best guess at which of two same-rank models is better, and it
  uses D-010's own main criterion again. The owner first chose a paired test between the two with
  D-010's listed order as the fallback. That rule was dropped before it was recorded, when the
  question came up of whether it also covers B and a same-rank rival: a listed order isn't a
  preference, so a paired test that falls back to it adds no information. One home for the name
  (`headline.model`) keeps the page and the file from disagreeing.
- **Alternatives (offered, not chosen):** a paired test between the two same-rank models, then
  D-010's listed order (chosen first, then dropped as above); a fixed order alone; a separate
  `selection` key.
- **Built:** `training/selection.py` (`select`); `evaluation/results.py` writes its result.
- **Result and no override (owner, 2026-12-06):** the rule picked the TCN (lowest mean; the LSTM
  ties it but is of the same rank; XGBoost, the nearest simpler model, is about two paired SEs
  behind). The owner asked whether so small a gap shouldn't go to the simpler XGBoost, and chose
  to keep the rule's choice: D-010 already prefers a simpler model when it's close, and
  switching after the result would be an override. The lesson for later work is to set a
  practical minimum gap or a running-cost tiebreak before the results (owner's global notes).
- **Status:** Active. 2026-12-06. Refines D-010 (a case it didn't cover) and D-080 (the schema
  allows `headline.model` and `headline.reason` before T27).

---

## D-082 · 2026-12-06 · The headline's final fit repeats CV's recipe as the 2025 fold (#207)

- **Decision (owner's choice, 2026-12-06, before any final fit; the recommended option):** the
  deployed model is made by the same procedure CV scored, run as one more outer fold whose year
  is 2025. `Tuned` scores each grid setting on 2022, 2023 and 2024 (each trained on every year
  before it, with the gap day), keeps the lowest mean MAE (the first in the grid on an exact
  tie), and refits it on every development row through 2024. No 2025 row is read (D-008).
- **Facts:** nested CV chose the TCN's setting fold by fold, and the folds disagree: of the nine
  (window × channels) settings, (14, 32) and (28, 16) were chosen twice each, two others once.
  So "the most-chosen setting" is a tie. The six outer folds took about 29 min in all, so one
  more fold is minutes.
- **Why:** the CV score belongs to the procedure (tune on the three years before, refit on all
  earlier years), not to any one setting, so deploying that procedure deploys what was measured.
- **Alternatives (offered, not chosen):** the last fold's setting (chosen on 2021–2023, so 2024
  never informs it); the most-chosen setting (a tie, so not offered as an option).
- **Built and run (#207, 2026-12-07 UTC):** `training/final_fit.py`. Its known-number check,
  fitted for 2024, chose fold 2024's setting (28 days, 16 channels) and matched its CV MAE. For
  2025 it chose 7 days and 32 channels, a setting no CV fold chose, which is the recipe working
  on 2022–2024; in 616 s, under D-010's 6-hour budget. The file is `data/models/tcn_final.bin`
  (sha256 starting `f2d6c1f09e2d`), MLflow run `e3270f9e5de4479da67f04561dc9ef81`.
- **Status:** Active. 2026-12-06. Refines D-010 and T23 ("retrained on the full development
  period"); applies to whichever variant D-010 picks.

---

## D-083 · 2026-12-06 · Each day's feature rows, kept once; a 28-day backfill (#211)

- **Decision (owner's choices, 2026-12-06, the recommended options):**
  1. **Where:** one Parquet file per target day, `features/daily/<target_day>.parquet` in the
     private bucket, written once (an existing file is reused, never rewritten), as the
     forecast records. Parquet keeps `build_features`' column types, so a stored row equals a
     rebuilt one exactly.
  2. **The backfill's PM2.5:** AirNow's hourly files fetched again, counted by measurement time
     (each row's `available_at_utc` set to the end of its hour), so a day has the 24 hours the
     live run had; the values are AirNow's final versions. Its weather is the GFS archive (the
     forecasts as issued, D-007, D-051). Its rows carry `backfilled = true`.
- **Also settled here (defaults, from the facts below):**
  - The daily run builds the target day's rows at issue time from AirNow's D-7 to D-1 (fetched
    each morning; D-1 is the forecast's own fetch) and live GFS (D-007), through
    `build_features`, the training code; PM2.5 is raw hourly, as in training (no validation
    step). A run late enough to see a GFS run published after the issue time drops it, so
    those weather features are blank and the row is kept (D-062).
  - It runs in the daily job **before the forecast**. Until a model reads the rows (#212), a
    failure there is logged by type and fails the run after the forecast and scores, as CAMS's
    save does (#78), so persistence is never held up by it.
  - The backfill fills the 28 target days before the first daily-written one, found in the
    bucket; a dry run unless given `--apply`.
- **Facts (checked 2026-12-06):** every AirNow hourly file sampled on two past days was last
  modified 7.7 h after its hour (its final rewrite); judged by that time, each day's last two
  hours fall after the next issue time. The GFS archive held all 72 hours of two recent 3-day
  spans with every value. The daily run bills 3 minutes (6 runs in December so far), so six
  more AirNow days a morning (144 files, about a minute) fit D-011's 500-minute month.
- **Why:** the TCN's window is each day's inputs as the live run had them (D-075), so they must
  be kept as built. Counting the backfill's hours by measurement time gives each day the hours
  the live run had; its only difference, AirNow's later values, is small (D-077's gap) and
  touches only the first 28 days of windows.
- **Alternatives (offered, not chosen):** JSON per day; the backfill's hours by last-modified
  time (22 of 24 hours a day).
- **Status:** Active. 2026-12-06. Refines D-062 (the same builder, kept daily) and D-075 (where
  the live windows come from).
  *2026-12-07 (#211, the skew note):* the backfill's weather is older than the daily run's. The
  GFS archive counts each run as available 18 h after it started (D-051), so at a backfilled
  day's issue time `known_at` picks an earlier run than live GFS would have offered, at longer
  lead times. Backfilled windows therefore carry slightly staler forecasts, on top of AirNow's
  final values; both touch only the 28 backfilled days, and the `backfilled` flag lets any later
  check set them apart. The issue's "storing a day twice is refused" is settled here as
  *reused* (point 1): a retry returns the stored rows unchanged, as `forecast.record.write_once`
  does.
  *2026-12-07 (#211, the key):* point 1's key moves to
  `records/forecast_date=<target_day>/features.parquet`, beside the forecast record and CAMS's
  save, as #211 asked. The Prefect role writes the private bucket only under `infra/main.tf`'s
  `private_prefixes`, so `features/daily/` would have been refused live; moto enforces no IAM,
  so every test passed. A test now checks every key a real run writes against those prefixes.
  The owner's choices (Parquet, one file a day, private, written once) are unchanged.
  *2026-12-07 (applied):* the first daily-kept day is 2026-12-08 (the 06:00 CST run after #211
  merged). On the owner's OK, `features.backfill --apply` kept 2026-11-10 to 2026-12-07
  (28 days, 280 rows), flagged `backfilled`.

---

## D-084 · 2026-12-07 · The daily record with a model: version 2, persistence beside it (#212)

- **Decision (owner's choices, 2026-12-07, the recommended options; no live model forecast had
  been made):**
  1. **The record's shape (version 2).** `forecasts` and `no_forecast` hold the forecast the
     day issued, and `method` names it: the promoted model's (`tcn`), or `persistence`.
     Persistence's own `forecasts` and `no_forecast`, made as issued that morning, sit beside
     them under `persistence` on every record, so the live snapshot can compare the two on the
     same days (SPEC § success criteria 4), as CAMS's save does (#78). A `model` block names the
     pointer's model file, its sha256, method, feature version, MLflow run and setting, and a
     `fallback` reason or null; it is null when no model is promoted. Scoring, `latest.json`
     and `history.json` keep reading `forecasts`.
  2. **A morning the model can't forecast at all** (no feature rows for the target day, or the
     model's forecast fails): the record issues persistence (`method: persistence`, the
     `model` block naming the reason) and is published as usual; the run still ends Failed,
     after scoring and CAMS, so the watchdog alerts. The live snapshot counts the model only on
     its own days (OUTLINE § The live record).
- **Also settled here (defaults, from the facts below):**
  - A monitor without its feature row for the target day is listed in `no_forecast` with a
    reason; persistence never stands in for one monitor, so a record holds one forecaster.
  - A model forecast row records how many of its window's days were padded (D-075).
  - D-066's refusals stand and grow by two: a model file that won't load, and a pointer whose
    `method` differs from the file's own model. Both are trust problems, not data gaps, so the
    run refuses rather than falls back.
  - The model's window reads the target day's rows as built that morning (in memory, so a dry
    run works too) and the kept rows of the days before it; no row dated after the target day
    is read.
  - torch and scikit-learn are the package's own dependencies; the Prefect export gains
    `--emit-index-url` for torch's CPU wheel (D-040). uv emits the CPU index globally (pip has
    no per-package index), and every requirement is hash-pinned, so no other file can install.
- **Facts:** #212's timing (2026-12-07): torch adds about 42 s a run, about 155 ledger minutes a
  month against D-011's 500. Persistence needs a valid D-1 and the model needs the target day's
  row, so the two can cover different monitors on one day. `latest.json` and the page show
  `forecasts` only, and the page doesn't read `method`.
- **Why:** the headline stays where every reader already looks, and persistence is kept as
  issued, the only way its live comparison is fair. Falling back for a data gap keeps the page
  forecasting while the alert still reaches the owner; the record says which forecaster spoke.
- **Alternatives (offered, not chosen):** both numbers on each monitor's entry (nulls where one
  forecaster can't cover a monitor); two records a day (two write-once steps that can split);
  no forecast on a model outage; a fallback that ends the run Completed.
- **Status:** Active. 2026-12-07. Refines D-066 (point 3's refusal of a valid pointer ends; a
  promoted model forecasts) and D-083 (a rows failure now also means a persistence day).
  *2026-12-08 (#224):* the fact that the page doesn't read `method` is overtaken: `latest.json`
  names the issuing forecaster and the page shows it (D-036's Status).
  *2026-12-30 (#383, D-121):* scikit-learn is held at the version that wrote the model file.

---

## D-085 · 2026-12-08 · The core suite by file, and a 50 s goal (#222)

- **Decision (owner's choices, 2026-12-08, each the recommended option):**
  1. **`--dist loadfile`** replaces `loadgroup` (D-071's mode): each file runs on one worker,
     so its one-time imports are paid once, not by each of the 12 workers. The `prefect`
     group hook and D-069's strict xfail stay; when a release applies groups, the modes are
     measured again.
  2. **The goal is a median of three quiet runs under 50 s** on the owner's PC (D-057's
     measure, D-071's worker count), D-079's ~13 % headroom over the median measured after
     the waste below was removed. CI's limit stays D-070's 135 s.
  3. Also (no choice needed): the backfill tests build their fake AirNow and GFS frames once
     per worker and give each test its own copies (about 0.85 s a test).
- **Facts (2026-12-07, 22:10 to 22:35 CST, owner's PC up 3.6 h, WSL stopped; pytest's own
  times, three rounds alternating after a cold run each):**
  - D-079's own commit `75a1201` (1,443 core tests): 40.2 / 40.4 / 41.0 s, median **40.4 s**,
    against 37.9 s on 2026-12-05 (the PC about 6.6 % slower). `main` `7915fd2` (1,635):
    47.7 / 47.4 / 47.5 s, median **47.5 s**.
  - Where the 7 s went (`--durations`, worker-seconds, mean of three): `test_backfill.py`
    +17.1 and `test_daily_rows_leakage.py` +9.4 (#211), `test_daily_job.py` +7.9 (#211,
    #212), `test_model_leakage.py` +4.4 (#212). Without the backfill file and the two new
    property files: 43.7 and 45.2 s, so the rest is spread over about 180 other new tests.
  - Each worker's first watchdog test spends about 3 s in setup (moto and boto's service
    models load on first use; 1.7 s alone, then 0.03 s a test): 12 times, 36 worker-seconds,
    already so at D-079. `test_daily_job.py` the same, 15 worker-seconds.
  - Modes on `main`, alternating: `loadgroup` 47.7 / 47.7 / 46.9 s (median 47.7),
    `loadfile` 45.3 / 45.6 / 45.7 s (median **45.6**). On 4 workers D-071 measured
    `loadfile` 2.1 s slower; with 12, the repeated imports cost three times as much.
  - With the backfill frames once: the backfill file alone 9.5 to 6.5 s; the suite by file
    44.2 / 44.3 / 44.8 s, median **44.3 s**.
  - pytest-xdist 3.8.0 (2025-07-01) is still the latest release: groups still don't apply.
- **Facts (2026-12-08, 09:57 to 10:08 CST, owner's PC up 31 min, WSL stopped; the same
  measure, three rounds after a cold run each, the order turned each round):**
  - The branch `d45b62c`: 48.8 / 50.2 / 49.6 s, median **49.6 s**, under the goal. `main`
    `7915fd2`: 52.4 / 53.8 / 54.7 s, median **53.8 s**; the branch was faster in each round.
  - The drift check `75a1201`: 44.8 / 45.8 / 45.9 s, median **45.8 s** against 40.4 s the
    night before, so the PC ran about 13 % slower; `main` moved by the same 13 %. At the
    night's speed the branch is about 43.7 s, near the 44.3 s above.
- **Why:** the repeated imports were waste, paid twelve times for nothing, and removing them
  changes no check. What's left is the new features' own tests and the property tests that
  guard the "must never" rules (validation 19 s, forecast leakage 14.5 s, feature leakage
  13.7 s by file), which D-079 kept whole. The goal moves only after the waste went, by the
  rule D-071 and D-079 set, so creep still shows within a task or two.
- **Alternatives (offered, not chosen):** keep `loadgroup`; keep 43 s and hunt more seconds
  (likely in the property tests); 46 s (about 4 % headroom: one task's tests break it).
- **Status:** Active. 2026-12-08. Refines D-071 (the mode) and D-079 (the goal's number).
  *2026-12-18 (#160, D-120):* the modes measured again once groups worked: `loadfile` stays
  (75.75 s against 80.05 s), the `prefect` group hook and D-069's check removed. That median is
  past this entry's 50 s goal. The owner chose not to pursue the goal further (no issue,
  2026-12-18); CI's 213 s limit (D-090) still applies.

---

## D-086 · 2026-12-08 · The weekly drift rule: Evidently with a stub, thresholds from our history (#232)

- **Decision (owner's choices, 2026-12-08, each the recommended option):**
  1. **Evidently through a compatibility stub.** Evidently 0.7.23, the newest release, fails at
     import on pandas 3.1 (the lock has 3.1.1): pandas removed
     `pandas.core.dtypes.common.infer_dtype_from_object`, which Evidently's legacy column-type
     test imports. `monitoring/evidently_compat.py` puts the name back as a function that raises
     `NotImplementedError`, never over a real one, and turns Evidently's telemetry off for the
     process (`DO_NOT_TRACK` and `ITERATIVE_DO_NOT_TRACK`, read at send time) before it loads.
     A test fails once an Evidently release imports without the stub: remove it then.
  2. **Evidently stays out of the daily run.** It is the `drift` dependency group, which `dev`
     includes; the daily export (`--no-dev`) is unchanged. Its tests carry the `evidently`
     marker (about 5 s to import) and run in their own CI job, *Evidently tests*, as MLflow's
     and the LSTM's do (D-068, D-075); `tests/lstm_guard.py` fails an unmarked test that loads it.
  3. **The drift rule** (`monitoring/drift.py`): each week, the last 28 days of live inputs
     against the same season (within 44 days of the window's middle, across the turn of the
     year; a 29 February middle falls on 28 February in other years) of the training years.
     The columns are the 6 PM and 10 weather inputs and the monitor mix (calendar excluded,
     D-013), by Evidently's normed Wasserstein distance (numbers) and Jensen-Shannon distance
     (the monitor). A column drifts at or over its own threshold (`>=`, Evidently's
     comparison); **any one drifted column is a flag**. A window short of 20 days isn't scored.
  4. **The thresholds** (`monitoring/drift_thresholds.json`, written by
     `monitoring/drift_calibrate.py` from 2009–2024 only): each column's 99th percentile of the
     ERA5 windows ending 2016–2020, against the same season of the years before each window.
     A weather column is raised to the GFS-archive windows' own 99th percentile (February to
     July 2024) when that is higher, because the live run feeds GFS forecasts where training
     had ERA5 (D-077); PM and the monitor never are. **Frozen:** never re-tuned after a live
     result; a change is a new D-entry.
  5. **Test-only warning filters, scoped to the third-party modules raising them** (D-029's
     one exception): six warnings from Evidently, plotly and litestar on pandas 3.1, each by
     message, category and module, so the same warning from our code still fails
     (`tests/unit/test_warning_filters.py`). One is raised while Python compiles Evidently's
     `text_match.py`, so its module is the file's path; it shows only on a fresh install.
- **Facts (2026-12-08, development data only, no 2025 row):**
  - Evidently's import on pandas 3.1.1 fails with the name above (upstream issue 1974, fix PR
    1978 unreviewed for six weeks; no upstream commit since 2026-09-10). Stubbed on 3.1.1
    against unpatched on 3.0.6, three 28-day windows: 51 of 54 values identical, the other 3
    (the monitor's distance) within 1e-16.
  - Evidently's defaults (threshold 0.1, half the columns): **100 % of 469 normal weeks
    flagged** (2016–2024, either window, either reference), yet °F temperatures caught 0 %
    of the time. All 10 monitors share one city's weather, so a window holds about one
    independent sample a day.
  - The calibration (`drift_thresholds.json`; Evidently 0.7.23; 8 min 40 s on 12 CPUs): 260
    ERA5 and 25 GFS windows (1 GFS window short); raised for GFS: wind speed, u, v and
    pressure. Flag rates on held-apart windows, ERA5 2021–2024 (209) and GFS August to
    December 2024 (22): no change **4.3 % and 9.1 %**; °F, pressure ×100, RH as a fraction and
    weather +1 SD 100 %; PM ×2 77 % and 91 %; PM ×1.3 13 % and 14 %; one monitor's PM at zero
    4.3 % and 9.1 %, no better than chance: that fault is value validation's, not drift's.
  - The same study in scipy (reproducing Evidently's distance to 3 decimals) gave ≥ 2 columns:
    2 % and 0 % false alarms but single-column breaks caught 5–18 %; the 7-day window: 23 %
    false alarms on GFS weeks.
- **Why:** v1's drift check fired almost every time and was ignored (D-013); measured here,
  the defaults would do the same. A threshold means something only against the noise of the
  sample it's applied to, so each comes from our own normal windows, and the rule is judged by
  both its false alarms and the breaks it catches. One column is enough because a unit slip
  usually hits one source; a false alarm every few months costs a review, and D-013 already
  has a drift flag confirmed on review before any retraining.
- **Alternatives (offered, not chosen):** hold pandas below 3.1 project-wide (it moves pandas
  under the TCN's first live days); drop Evidently for scipy (drops a learning goal); ≥ 2
  columns over; Evidently's defaults.
- **Status:** Active. 2026-12-08. Refines D-013 (the weekly drift check) and D-067 (the
  ignored warnings). The weekly job,
  the flag file and the relay are #234 and #235.
  *2026-12-08 (#234):* the weekly job, its frozen reference and what goes public are D-088;
  the live window uses this rule's complete-row filter (`drift.complete_rows`).
  *2026-12-09 (#239):* the rule itself (`drift.drifted`) refuses a distance that is not a
  finite number by column name (`DriftRuleError`), never compared: `nan >=` any threshold is
  False, so the column would never drift. The weekly run already refused one (D-088); now the
  calibration's path does too. And `drift.report` hides one numpy warning, around the
  Evidently call only: "invalid value encountered in divide" from `np.corrcoef`'s module,
  raised by Evidently's correlation display when a column has no spread (`precip_total` in a
  dry month). The distances never read that matrix, and are unchanged with the warning left
  on. Every other warning still shows; D-067's test-only filters are unchanged.

---

## D-087 · 2026-12-08 · The retrain rule, persistence scored beside the model, flag files (#233)

- **Decision (owner's choices, 2026-12-08, each the recommended option):**
  1. **Persistence is scored beside the model.** `score.json` names the record's `method` and,
     for a version-2 record (D-084), scores persistence's forecast against the same actuals
     (`persistence.monitors`). A version-1 record scores as before. Neither field goes
     public: `history.json` builds its score field by field (a test proves it unchanged).
  2. **The retrain rule** (`monitoring/retrain.py`), refining D-013's "rolling 30-day MAE
     worse than persistence's for 14 days in a row":
     - a day is judged only if the promoted model issued it (not persistence, as on a
       fallback day);
     - its comparison pools the absolute errors of every monitor-day scored for both forecasts
       over the 30 days ending that day, counting only model-issued days, as CV pools them;
     - with fewer than 20 such days, the day has no comparison;
     - worse means strictly greater (a tie isn't worse);
     - the rule flags on the 14th compared day in a row that is worse, once per streak;
     - a day without a comparison neither adds to nor breaks the streak, and a compared day
       that isn't worse ends it.
  3. **A day is judged only once every earlier due day is settled:** scored, with nothing to
     score, or past the 7-day catch-up. A day that failed to score holds back every later
     day until it is scored or leaves the week (`settled_through`), so a late score can never
     contradict a flag already sent.
  4. **Flag files, written once** (`monitoring/flags.py`, under `reports/flags/`, inside the
     pipeline role's `reports/`): a retrain flag per flagged day
     (`retrain/day=<D>/flag.json`), and for a failed scoring one note per run day
     (`scoring/forecast_date=<run day>/note.json`) naming the failed days and their error
     types. Both hold dates, counts, rule names and type names, never a measurement. The
     watchdog relays them (#235): an email for each, a GitHub issue for a retrain flag only.
     This keeps D-042's promise of an email for a failed scoring.
  5. **In the daily job:** the check runs after scoring and `history.json`, before CAMS. A
     failure while judging or writing is logged by type and held; the run finishes its other
     steps, files its minutes, then fails, as a rows failure does (D-083). A day that failed
     to score still fails the run, now after the last step. A dry run judges and writes
     nothing.
- **Why:** D-013's one line left the windows, the pairing and the streak's edge cases open, and
  each changes when a flag fires. Pairing the same monitor-days keeps a monitor missing from one
  forecast from tilting the comparison. Pooling matches how CV scored the models. Counting only
  model days keeps the launch period and fallback days out of the model's record. Judging only
  settled days and writing each file once means a flag is sent at most once and never
  withdrawn.
- **Facts (2026-12-08):** no model-issued day is scored yet (the TCN issues from 2026-12-09, D-084,
  so its first comparison is due about 20 days later). 15 planted mistakes were caught by the
  new tests: a tie counted as worse, 19 days enough, a 31-day window, a flag every day past the
  14th, a streak that a not-worse day doesn't end, a gap that breaks it, a fallback day judged,
  a pending failure ignored, unpaired monitors counted, persistence's error sign, a version-1
  score treated as the model's, a dry run that writes, an overwrite, and a swallowed failure
  of either kind.
- **Alternatives (offered, not chosen):** judge a day as soon as it is scored (a late score can
  make an earlier flag wrong and send a second one); judge only days past the catch-up week
  (every flag a week late); a mean of daily MAEs (weights a day with 3 monitors like one with
  10); a scoring failure that also opens an issue.
- **Status:** Active. 2026-12-08. Refines D-013 (the retrain trigger) and D-042 (the email
  for a failed scoring). The relay: D-089 (#235). *Superseded in part 2026-12-10 (D-097):*
  persistence's score goes public in `track.json` (#279); `score.json` is unchanged.

---

## D-088 · 2026-12-08 · The weekly drift run: own deployment, private report, public verdict (#234)

- **Decision (owner's choices, 2026-12-08, each the recommended option):**
  1. **Its own Prefect deployment**, `weekly-drift` (scoped at midday, point 3): it installs
     `requirements/prefect-drift.txt`, the daily run's pins plus the `drift` group, through
     its own `pull` steps, so the daily run never installs Evidently (D-086). A manual run is
     a dry run; only the schedule publishes.
  2. **The full Evidently report stays private; a verdict goes public** (evening, superseding
     the midday scoping's point 6, the report as public HTML). The dated report is saved in
     the private bucket; `drift/latest.json` in the public bucket holds each column's
     distance, threshold and verdict, the window, the flag and D-025's "preliminary, not
     validated" notice, through a strict schema (`drift_latest.schema.json`) and the
     existing secret scan.
- **Also settled here (defaults, from the facts below):**
  - **When:** Mondays 07:00 America/Chicago, an hour after the daily run; its 30-minute limit
    ends before the watchdog's 08:00 check (a test keeps both).
  - **The window:** the kept rows (D-083) of the 28 target days ending on the run day, the
    Chicago date of the run, with every numeric input present (`drift.complete_rows`, now the
    calibration's rule too, so the two can't differ). Under 20 days it isn't scored: the week
    is recorded and published as `short`, and the run logs a warning.
  - **The reference:** the 2009 to 2024 feature table's development rows, cut to the day and
    the drift columns (44,172 rows, 5,353 days), the same rows the thresholds were calibrated
    against. It lives at `models/drift/reference.parquet` in the private bucket, which the
    pipeline role may only read (D-066); `monitoring/drift_reference.json` holds its sha256
    and its source table's, which must equal `drift_thresholds.json`'s. The run refuses any
    other bytes. The owner uploads it once (`drift_reference --apply`).
  - **Order, each step written once:** the report's HTML, then the summary (the durable
    record, `reports/drift/week=<run day>/`), then on a flag the flag file
    (`reports/flags/drift/week=<run day>/flag.json`, column names and counts only, #56), then
    the public verdict, which never goes back to an earlier week. A failure stops every later
    step; a rerun reuses the stored summary and builds nothing.
  - **Refusals:** a report whose drifted count differs from the rule's, or a distance that
    isn't a finite number, fails the run by column and writes nothing. This closes, for the
    live run, the gap #239 found (a `NaN` distance never flags).
  - **Minutes:** every run files its minutes in the compute ledger (D-040), as the daily run
    does; a local run (`drift_job`, no Prefect run ID) files none.
- **Facts (2026-12-08):**
  - Evidently 0.7.23's HTML report, built on synthetic rows, is one 4.8 MB page bundling
    React, MUI and Plotly (no outside script). The secret scan's word pattern matches it 178
    times (`token`, `password` in that code); loosening the scan is against the project's
    rule (D-029).
  - The pipeline role may write only `*.json` to the public bucket (`infra/iam.tf`), so a
    public HTML file needed a Terraform change.
  - Prefect 3.9.5 uses a deployment's own `pull` when it has one, else the file's
    (`prefect/cli/deploy/_core.py`).
  - `prefect-drift.txt` pins 159 packages against the daily file's 126, each shared one at
    the same version (a test keeps that).
  - 20 planted mistakes: 19 caught by the new tests. The 20th, a window read 3 days past the
    run day, is stopped by the second guard (`current_window`'s cut); planted with both
    guards broken, the leakage property and three unit tests catch it.
- **Why:** the verdict is what a reader needs, and it passes the checks every public file
  already passes, with no new permission. Writing the private record before anything public,
  each step once, keeps D-011's at-most-once rule for a weekly job. Freezing the reference by
  hash ties the live comparison to the calibration that set the thresholds.
- **Alternatives (offered, not chosen):** the HTML report public (a Terraform change for one
  `.html` key, a scan that skips Evidently's bundled code, a banner put into Evidently's
  page); the verdict now and the HTML in a later issue.
- **Status:** Active. 2026-12-08. Refines D-086 (where the weekly rule runs and what it
  publishes) and D-013 (the weekly drift check). The relay of the flag file: D-089 (#235).
  *2026-12-09 UTC (#234 closed):* deployed (`weekly-drift`, id `5d7ec188…`; `daily-forecast`
  kept its id). The reference was uploaded once and checked against its sha256. A manual dry
  run in Prefect Cloud completed: the install took 1 min 49 s, the check 9 s, and it billed
  **5 min** with the same verdict as the local dry run (28 of 28 days, no column drifted). It
  wrote no report, flag or public file. Weekly, that is about 20 to 25 min a month.
  *2026-12-09 UTC:* the flag file's relay and a Monday 09:00 email if the summary is missing:
  D-089 (#235).
  *2026-12-09 UTC (#236, owner's choices):* the page shows the verdict: a line (the week, what
  drifted, the days of inputs; a short week says it wasn't checked), every column's distance
  and threshold, and the file's own notice, inside the content hidden until go-live (D-036). A
  missing file or one of another version shows one line and never stops the forecast. The
  owner's first report (D-023) is a local dry run's, saved by `drift_job --html` to a new file
  in `data/` only, then the first scheduled one fetched from the private bucket.
  *2026-12-14, the first scheduled run:* Monday 07:00 Chicago (13:00 UTC), `publish` by the
  schedule.
  - It wrote `report.html` (4.8 MB) at 13:02:46 UTC, `summary.json` a second later, then the
    public `drift/latest.json` (13:02:47), in that order.
  - Verdict: `scored`, 28 days (2026-11-17 to 2026-12-14), 17 columns, none drifted, no flag
    file. Billed **4 min**; December's runs so far 65 minutes,
    on course for about 180, under SPEC criterion 7's 300.
  - The watchdog's 08:00 and 09:00 checks ran without an error. The summary was there, so
    D-089's Monday email didn't fire. No manual action.

---

## D-089 · 2026-12-09 · The watchdog relays flags: markers first, at most once, issues looked up (#235)

- **Decision** (the owner's choice at #30's scoping, 2026-12-08, made concrete here as
  defaults; the owner may revisit at the PR):
  - **Where:** the watchdog Lambda (D-041), at both daily checks, after its other checks; a
    failure in one never skips another. The pipeline only writes flag files (D-087, D-088).
  - **What is relayed:** every file under `reports/flags/` without its done markers: a drift
    flag (`drift/week=<D>/flag.json`) and a retrain flag (`retrain/day=<D>/flag.json`) get an
    email and a GitHub issue in this repo; a scoring note (`scoring/forecast_date=<D>/note.json`)
    gets an email only (D-087).
  - **Checked field by field first:** exact field sets; ISO dates, the key's date equal to the
    body's; whole counts of at least 1, a drift count equal to its columns; rule numbers
    `D-NNN`; column and error names identifier-shaped; a UTC write time. Any other file under
    the prefix, or a field out of shape, is refused by its key and field name, never its
    value (#56), and nothing is sent for it.
  - **At most once, step by step:** each step (email, issue) writes a create-once
    `<step>-attempt-<n>.json` under `reports/flag-relay/<flag path>/` before it acts and
    `<step>-done.json` after. An attempt taken by another check is left to it.
    - **Email:** only a 4xx answer from SNS means it wasn't sent: a `refused-<n>` marker is
      written and the next check sends again. Any other failure (a timeout, a 5xx, a lost
      reply) leaves the outcome unknown, and the email is **never resent**; the error email
      names the flag instead.
    - **Issue:** after any failed attempt, the next check first lists the repo's issues updated
      since the first attempt (less 5 minutes) and looks for the flag's key in a body, pull
      requests excluded. If it is there, the done marker is written; if not, a new attempt opens
      it. Past 10 pages of 100, the check fails and emails instead.
  - **Every failure emails and re-raises** (D-041): each failed flag or step is emailed as it
    happens, the others still go, then one error ("the flag relay failed N step(s)") fails the
    invocation, so the error alarm fires too.
  - **Drill:** a flag file under `reports/flags/drill/` relays like a real one, says DRILL in
    its email and `[DRILL]` in its issue's title, and keeps its markers under its own path, so
    it can't use up a real flag's (#236 writes one).
  - **Mondays at 09:00:** if `reports/drift/week=<Monday>/summary.json` (D-088's durable record)
    is missing, one email. Nothing is started: the weekly run has no backup trigger.
  - **The token:** a fine-grained token, this repo only, Issues read and write, at the SSM
    SecureString `/pm25-forecast/github-issues-token`, created by the owner (TOKENS.md). The
    Lambda's role may additionally list `reports/flags/`, `reports/flag-relay/` and
    `reports/drift/`, read the first two, write only `reports/flag-relay/`, and read that one
    parameter (`terraform test`).
- **Why:** "record before the outward action" and "at most once" only meet a retry where the
  relay can tell "it didn't happen" from "it may have": GitHub can be asked, SNS can't. A lost
  flag email is still covered, because the error email names the flag. The strict schema keeps
  a measurement from riding into a public issue, whatever a future writer puts in a file.
- **Facts (2026-12-09 UTC):**
  - GitHub's "List repository issues" filters `since` on the last update time, returns pull
    requests too (marked `pull_request`), at most 100 a page; "Create an issue" answers 201
    ([GitHub REST docs](https://docs.github.com/en/rest/issues/issues), read 2026-12-09).
  - The SNS pages read (FIFO topics, message deduplication) describe deduplication for FIFO
    topics only, with the subscribe page pointing FIFO topics to SQS; none offers it for a
    standard topic with an email subscription (read 2026-12-09). So no email is deduplicated
    by SNS here.
  - No flag file or drift summary was in the private bucket at the time, so the first deploy
    relays no backlog.
  - 10 planted mistakes in the relay: 8 caught at once; 2 (a 5xx read as refused, a pull
    request taken for the issue) passed until their tests were strengthened, then caught. 2
    planted grant mistakes (the role writing flag files, any parameter) were caught by
    `terraform test`.
- **Alternatives (considered, not offered: the global rule decides):** resend every failed
  email (a lost reply would send it twice); never retry (a throttled email would need the
  owner); an issue label as the lookup key (GitHub drops labels silently without push access,
  per the same docs).
- **Status:** Active. 2026-12-09 UTC. Refines D-041 (the watchdog), D-087 and D-088 (the flag
  files' relay).
  *2026-12-09 UTC (#245 merged, `1708c39`):* deployed. The owner made the issues token and
  stored it in SSM, then applied the plan (0 added, 2 changed: the Lambda and the watchdog
  role's policy) at 17:23 UTC; a second plan showed no changes. The Lambda's `CodeSha256`
  matched the zip built from `1708c39`. A real verify invoke for 2026-12-10 returned
  `"record": "present"` and `"flags": {}`, sent no email, and its log held no token.
  *2026-12-09 UTC (#236, owner's choice: a drift drill only):* the drill's writer,
  `monitoring.drill`: the weekly run's own flag body, its one column named `drill`, at the
  weekly run's key under `reports/flags/drill/`, create-once, a dry run unless `--apply`. The
  watchdog's next scheduled check relays it; a test reads it through the relay's `_read_flag`.

---

## D-090 · 2026-12-09 · CI's suite limit: 213 s, D-046's rule on seven measured runs (#246)

- **Decision (owner's choice, 2026-12-09, the recommended option):** CI fails the core test
  step past **213 s** (`SUITE_BUDGET_S`): D-046's rule, 1.45 × the slowest run measured,
  146.8 s. It supersedes D-070's 135 s, which rested on one slowest run (93.2 s). The plugin,
  the tests and the local goal (D-085's 50 s median on the owner's PC) are unchanged.
- **Facts (2026-12-09 UTC, #246's measurement):**
  - `main` at `44b8e89`, its CI dispatched six times one after another (the workflow's
    `concurrency` cancels a run on the same ref), 4 workers each, 1,920 tests passing every
    time: 99.9, 129.9, **146.8** (over 135), 131.5, 96.5 and 79.5 s. A seventh, on a probe
    branch with `--durations` added and never merged, took 98.7 s. The same day, #250 took
    138.9 s and `main`'s records push 145.1 s, every test passing.
  - The probe's test time: 294 s summed (255 s in test bodies, 37.5 s in setup); the property
    tests 105 s, the rest 189 s. The largest setups were one-off imports (Prefect, 4.7 s) and
    the watchdog's moto inbox (1.6 to 2.2 s a file, after #245). No per-test cost like #245's
    RSA key was found.
- **Why:** the spread is the runner's (1.85× on unchanged code, as D-070 also found), not the
  code's. Keeping 135 s with D-046's headroom needs the slowest run under about 93 s, a cut of
  about 37% that would fall mostly on the must-never property tests. A rerun until green would
  be chance. D-046's rule exists for this noise; it now rests on seven runs instead of one.
- **Cost:** on a fast runner (about 80 s) the suite could grow about 2.7× before this fails.
  D-085's goal on the owner's PC stays the guard against creep.
- **Alternatives (offered, not chosen):** the property tests in their own required job (the
  core job's slowest about 94 s, so 1.45× is about 137 s: the limit would still rise a
  little, and the ruleset gains a check); that job and both limits set by this rule.
- **Status:** Active. 2026-12-09 UTC. Supersedes D-070; refines D-046.

---

## D-091 · 2026-12-09 · T27's key: only the single test read touches 2025 (#79, #81)

- **Decision (owner's choice, 2026-12-09, the recommended option):** a key object,
  `airwatch.evaluation.guard.TestRead`, that only `airwatch.evaluation.final_test` (T27) creates,
  after its freeze flag and one-time marker. Without it:
  - the bootstrap (`mae_gap_interval`) refuses any row dated in the test year (`TEST_YEAR`);
  - `results.write` refuses any filled test-period key (`headline.test_mae`,
    `headline.skill_vs_persistence`, every leaf of `test_vs`), before the schema check, and
    writes nothing.
  The refusal is a `TestPeriodError` naming the place and the count, never a value. A scan test
  reads every module under `src/` and `scripts/` and fails if any file but `final_test.py` calls
  `TestRead` (directly, by attribute or through `__new__`) or imports it under another name; the
  scan is shown to catch each of those forms. Only an exact `TestRead` passes, not a subclass.
  The schema's null-only test-period keys (D-080) stay as a second wall until T27 widens them.
  #79's chart writers take the same key for any test-period values they carry.
- **Facts:** before this, the schema was the only guard on `results.json`, and T27 has to widen
  it; the bootstrap never looked at its dates. `split.require_dev` already keeps 2025 out of
  training and CV.
- **Why:** the key checks both what (a 2025 date, a filled test key) and who (one creator), so a
  mistaken call fails at run time and a mistaken creator fails in CI. T29's live snapshot (2026
  dates) still runs the bootstrap without it. It stops mistakes, not intent.
- **Alternatives (offered, not chosen):** a code scan alone (blind to dates, and it would block
  T29's live bootstrap); a switch, an environment variable or flag file (once on, every path
  passes, and a test can set it); a separate test-read file merged by `results.py` (moves the
  question to who writes that file).
- **Status:** Active. 2026-12-09. Refines D-080 (who may write the test-period keys) and serves
  D-008 (**Frozen**, unchanged).
  *Corrected 2026-12-09 (#79, the chart writers' branch):* the one creator is
  `airwatch.training.final_test`, beside `final_fit.py`, where SPEC § Structure places T27's
  script; `evaluation.final_test` was the implementer's slip, not the owner's choice.
  *Refined 2026-12-16 (D-112):* the freeze flag (the typed flag and the Chicago date) and the
  write-once markers in detail; the loaders refuse a day or part after 2024 without the key.
  *Refined 2026-12-16 (#366, D-114):* a live-only write may copy the test keys already on
  disk through unchanged, never create one, so the snapshot can follow the test read.

---

## D-092 · 2026-12-09 · Charts 2 to 4's data: months with counts, four on bad air, city means live (#79)

- **Decision (owner's choices, 2026-12-09, each the recommended option; no 2025 or live result
  seen):** `airwatch.evaluation.charts` builds each declared chart's data (D-044) into
  `results/`, in full precision, as chart 1's (D-080):
  1. **Chart 2, error by month** (`chart_months.json`): for each month of 2025, the headline
     model's and persistence's MAE and the month's row count (monitor-days); **no interval**.
     A month without rows is kept, with nulls, so a gap shows as a gap.
  2. **Chart 4, bad-air days** (`chart_bad_air.json`): recall on 2025's days rated
     Unhealthy for Sensitive Groups or worse, for the headline model, persistence, climatology
     and CAMS, each with its **counts** (days called, bad-air days). Recall and the day count
     come from `training.cv.score`, the one home of D-009's rule.
  3. **Chart 3, the live record** (`chart_live.json`): each scored day up to the snapshot's
     date, the **city mean** of the issued forecast and of the actual over the monitors
     scored that day, with the day's MAE (the score's own), its monitor count and its
     `method`, so the persistence launch days are marked apart.
  Charts 2 and 4 hold test-period values, so their builders need T27's key (D-091); every row
  must be in 2025 and none blank. Chart 3 reads the daily scores (T10) and refuses a day past
  the snapshot or a day twice. `charts.CHARTS` names the four files; a test ties each declared
  chart to its writer.
- **Facts:** a month is about four of D-045's seven-day blocks, a quarter about 13. Phoenix's
  seasons cross quarter lines (winter burning about November to February, summer dust across
  Q2 and Q3). In 2019 to 2024 there were 3 to 40 bad-air monitor-days a year, about 18
  typical. Each live day has a forecast and an actual per monitor (10 monitors); the public
  `history.json` already shows each monitor's actual and error and the city's MAE.
- **Why:** months show the seasonal shape the chart exists for, the counts show how thin a
  month is, and the year's interval (D-045) answers how sure; breakdowns stay descriptive.
  With about 18 bad-air days, one day moves recall by about 6 points, so the counts are shown.
  The headline model beside the three baselines is the bottom line's line-up, and the main
  version, not the best-looking variant. A city mean reads as "forecast against what
  happened"; the day's MAE beside it shows what a mean hides when errors cancel.
- **Alternatives (offered, not chosen):** chart 2 with a monthly interval, by month without
  counts, or by quarter with intervals (the owner asked about quarters; rejected for the
  seasons above), or months with quarterly intervals beside; chart 4 with all six variants or
  with persistence only; chart 3 as the highest monitor, as a daily MAE line, or one panel per
  monitor.
- **Status:** Active. 2026-12-09. Refines D-044 (charts 2 to 4's contents); serves D-091.
  *Refined 2026-12-10 (#80, D-094):* until T27 and T29, charts 2 to 4's files hold their
  pending shape, written by code and overwritten in place by their writers.

---

## D-093 · 2026-12-10 · The CV fold-leakage property runs with no deadline (#262)

- **Decision (owner's choice, 2026-12-10 UTC):** `tests/property/test_cv_leakage.py`'s
  `test_rows_after_the_training_days_never_change_a_folds_forecasts` carries
  `@settings(deadline=None)`, as D-060's validation properties and every other leakage
  property already do; a test in that file fails if it loses it. The file's other property
  (climatology per monitor) keeps the default.
- **Why:** caught on 2026-12-10 in the first full-suite run with coverage on 12 workers, as
  CI runs it: `FlakyFailure` around `DeadlineExceeded`, one example 257.72 ms against the
  default 200 ms, then 193.22 ms on replay. Each example runs the whole CV three times
  (before, then once per fold in the drawn years), about 55 ms on a quiet PC (#262). The
  default profile is derandomized, so a logic failure would fail every run; this one comes
  and goes with load. `training/cv.py` is in the mutmut list, so a timing failure there could
  also count a mutant as killed, D-060's reason.
- **Not a loosened check:** the deadline isn't part of what the property proves (rows after a
  fold's training days never change its forecasts). Speed is the suite budget's job (D-046,
  D-090).
- **Alternatives (offered, not chosen):** cheaper examples under the default deadline (fewer
  or smaller drawn tables: still exposed to a busy runner or mutmut, and it narrows the
  search); a larger fixed deadline such as 1 s (rarer failures, still possible under mutmut,
  and an arbitrary number).
- **Status:** Active. 2026-12-10. Refines D-060 (extends its rule to this property).

---

## D-094 · 2026-12-10 · The charts drawn at build time: matplotlib, pending files (#80)

- **Decision (owner's choices, 2026-12-10, each the recommended option; no 2025 or live result
  seen, the drawing built and tested on made-up data only):**
  1. **matplotlib draws each chart as SVG** (`airwatch.evaluation.draw`), in the `docs`
     dependency group. The bytes are the same on every run and machine: a fixed hash salt, no
     date or tool version, text laid out with matplotlib's own DejaVu Sans. Each SVG carries
     the chart's title and alt text as `<title>` and `<desc>` (`role="img"`).
  2. **Charts 2 to 4 have committed pending files** until their results exist: the real shape
     with every value null (a pending month has `rows: null`, an empty month `rows: 0`),
     written by `python -m airwatch.evaluation.charts --pending` only where no file exists,
     then overwritten in place by T27's and T29's writers. A pending chart draws a visible
     "Pending" placeholder; chart 1's test bar is marked pending alone.
  3. **Drawing is its own step before `zensical build`**, in CI's docs job and in
     DEVELOPMENT.md, into `docs/charts/` (gitignored, never committed).
  4. **Pages show a chart with the `chart()` macro** (owner's choice: `docs/models.md` and
     `docs/live.md` added now as bare skeletons). The macro fails the build on an undeclared
     chart, a chart not drawn, or a drawing older than its data (its `<desc>` no longer
     matches); CI also proves the build fails with one chart removed.
- **Rules that hold the chart to the numbers (`airwatch.evaluation.chart_text`):** every
  chart file fits `schemas/charts.schema.json`, checked by every writer and by the drawing; a
  chart is pending exactly while its `results.json` leaf is null (`headline.test_mae` for
  charts 1, 2 and 4, `live.as_of` for chart 3), and a half-filled file or a disagreement is
  refused before anything is drawn. So a placeholder can't reach the site beside a real
  number, and a result can't appear before `results.json` holds it. Each chart's page and
  title live in `chart_text.SHOWN`; a test ties them to `charts.CHARTS` and to the pages.
- **Facts checked before asking:** Zensical 0.1.3's strict build passed a page whose image
  didn't exist (exit 0, "No issues found"); a docs macro that raises fails it (exit 1). One
  matplotlib chart drew in about 0.2 s after a 2.8 s import, and drew identical bytes twice.
- **Why:** a chart drawn by hand goes stale like a typed number (D-044); the strict build
  doesn't guard images, so the macro must; a committed pending file keeps "every declared chart
  has a data file" true with no exception, and the drawing has one path. A separate step keeps
  the build read-only and testable.
- **Alternatives (offered, not chosen):** hand-written SVG; Vega-Lite (Altair and vl-convert);
  no pending files, a missing file read as pending; drawing inside the macros module as the
  build starts; leaving the pages to T28.
- **Status:** Active. 2026-12-10. Refines D-044 (how the charts are drawn) and D-092 (what charts
  2 to 4 hold before their results).

---

## D-095 · 2026-12-10 · Each chart's drawing is pinned by a checksum (#80)

- **Decision (owner's choice, 2026-12-10, the recommended option of three):** the sha256 of each
  chart drawn from the made-up fixtures (four charts, filled and pending) is stored in
  `tests/unit/evaluation/chart_snapshots.json` with the matplotlib version that made it. A test
  fails on any changed drawing, and a separate test names a matplotlib version change. After an
  intended change: `uv run python -m tests.unit.evaluation.chart_snapshots --update`, then look
  at the charts before committing.
- **Facts:** the first mutmut run on `draw.py` (GitHub, 15 min) left 393 mutants alive, nearly
  all cosmetic (a colour, a font size, a padding): the tests checked what a chart says, not how
  it looks. The eight drawings were byte-identical on Windows and Linux (WSL), 2026-12-10. A
  planted title font size (11 to 12) passed the 56 older tests and failed all eight snapshots.
- **Why:** it pins the whole look at once, which no set of content tests can, and keeps
  `draw.py` in the mutation list (D-029 allows scoping out only files we don't own).
- **Cost:** an intended style change, or a matplotlib upgrade from the weekly lock job (D-058),
  fails until the snapshots are refreshed; the failure says how.
- **Alternatives (offered, not chosen):** kill only the survivors that change what a chart says
  and explain the rest as cosmetic in the journal; take `draw.py` off the mutation list.
- **Status:** Active. 2026-12-10. Serves D-094.

---

## D-096 · 2026-12-10 · The report's switch: committed in pages.yml, off until the owner's go (#82)

- **Decision (owner's choices, 2026-12-10, each the recommended option):**
  1. **The switch is `REPORT_LIVE` in `pages.yml`'s top-level `env`, committed, default
     `"false"`.** Not `PAGES_GO_LIVE` (still the deploy gate, D-036) and not a repository
     variable: turning the report on is a reviewed PR, its date is in the history, and a local
     dry run reads the same value CI does.
  2. **Who turns it on: only the owner,** after T28's write-up is in (D-044). An agent never
     sets it, nor opens that PR unasked. The PR that turns it on also changes three things, and
     tests require all three to move with it:
     - `site/index.html` links to `report/`;
     - the report's nav links back to `/pm25-forecast/`;
     - the workflow's trigger paths gain the report's inputs (`docs/**`, `results/**`,
       `zensical.toml`, `src/airwatch/**`, `pyproject.toml`, `uv.lock`).

     `test_the_report_stays_off_until_the_owners_go_after_t28` is edited in that same PR.
  3. **One builder, `airwatch.devtools.pages_artifact`,** for the Pages workflow, CI and this
     PC:
     - it copies the page's three files byte for byte;
     - with `--report true`, it draws the charts (D-094), builds the docs strictly into a
       cleaned `site_build/` and copies that into `report/`;
     - it refuses a non-empty output folder, a missing page file or a report without its front
       page;
     - `compare` diffs two trees by sha256 and path, never by the tar's timestamps.
  4. **Trigger paths come with the switch:** while it is off, the build never reads `docs/`, so
     starting it from a docs change would only redeploy the same bytes.
  5. **The combined tree is link-checked on every PR:** CI's docs job builds the switched-off
     and switched-on trees as a dry run, never uploaded. `compare` requires the second to only
     add files under `report/`, and lychee runs on it. The Pages build runs the same lychee
     step, with the same arguments (a test compares the two), before every upload, switch on
     or off.
- **The tree is laid out like the host:** the artifact is built in `_site/pm25-forecast/` and
  lychee's root is `_site`. With `site_url` set, Zensical writes root-absolute links
  (`/pm25-forecast/report/…`) into `404.html`, which a root of the artifact itself can't
  resolve. The upload is `_site/pm25-forecast/`, so the published files are unchanged.
- **Facts checked:**
  - Run 48385562131's artifact (2026-12-09, downloaded before its one-day expiry) holds exactly
    `index.html`, `app.js` and `style.css`. The switched-off build matches it file for file
    (sha256 `a4e61bfb…`, `e7a37197…`, `f3bf2bce…`).
  - The switched-on build adds 21 files, all under `report/`.
  - lychee 0.24.2 passes the combined tree. With `--offline`, it drops `https://` links before
    any `--remap`, and an `--include` doesn't override an `--exclude`. So the report's
    canonical URLs aren't link-checked (a test pins `site_url` instead), and the back link is
    the root-absolute `/pm25-forecast/`, which the host layout does check. Zensical's strict
    build keeps such a nav entry as written.
  - Zensical 0.1.3 builds the same bytes twice, and clears `site_build/` itself (the builder
    clears it too).
- **Merging this deploys:** `PAGES_GO_LIVE` is on, so the push that merges a `pages.yml`
  change redeploys. With the switch off, that deploy republishes the same three files.
- **Why:** a committed switch keeps the switch, the links and the triggers in one reviewed
  change. One builder means the dry run is the real build. A check that runs on every PR finds
  a broken link before go-live, not at it.
- **Alternatives (offered, not chosen):**
  - a repository variable like `PAGES_GO_LIVE`, with the build inserting the page's link;
  - the build steps inline in `pages.yml`;
  - the report's trigger paths added now;
  - the combined tree checked only in the Pages build.
- **Status:** Active. Owner's choices, 2026-12-10. Refines D-044 (how `/report/` is built and
  switched); D-036's go-live gate is unchanged.

---

## D-097 · 2026-12-10 · The page's live record and map (T25): three baselines, no library (#31)

- **Decision (owner's choices, 2026-12-10, one at a time, before any live score was looked
  at):**
  1. **All three baselines on the page now:** persistence, CAMS and climatology. *Against the
     agent's recommendation* (persistence and CAMS now, climatology in its own issue later).
  2. **Climatology is one frozen table** (#278): each monitor's value at every place on the
     366-day calendar, built once from the 2009–2024 rows (D-008) by
     `baselines.climatology` itself, run on every monitor × every day of 2024 (a leap year,
     so the 366 days are the 366 places). It is the feature table's rows joined to their AQS
     labels, as CV's `run_cv.run` joins them. The file (`training/climatology_table.json`)
     carries its source table's sha256 and its values' sha256, checked on every load; it is
     never rebuilt after a live result (`save` refuses an existing file). 2025 is never read
     (`split.require_dev`).
  3. **The baselines are scored at publish time** (#279), rebuilt each run from immutable
     inputs: each `score.json`'s actuals, each record's issued and persistence forecasts, each
     `cams.json`, and the table. No new private writes and no backfill; past days fill in at
     once, as `history.json` is rebuilt from the records (D-036).
  4. **One common set of monitor-days:** every line uses only the monitor-days where the
     issued forecast and all three baselines have a value, so no line looks better by
     skipping hard days. Days before CAMS saves began (about 2026-11-26), and any day CAMS
     lacks one of its 24 hours, drop from every line.
  5. **Rolling MAE:** pooled over those monitor-days in the last 7 calendar days, drawn only
     when all 7 are scored, restarting when the forecaster changes (D-044's split). Each
     point carries its monitor-day count.
  6. **No chart library:** the map and charts are SVG drawn by the page's own code
     (`createElementNS`, text as `textContent`). The CSP stays `'self'` plus the public
     bucket. Refines D-036 ("T25 pins its version") and SPEC's Site row.
  7. **`latest.json` version 3** (#279): every monitor, forecast or not, carries its `lat` and
     `lon` from `sites.py`, required by the schema. The page reads version 2 or 3 and hides
     the map on 2, which covers the time between the page's deploy (at merge) and the next
     06:00 run (Prefect clones `main`, D-040). `history.json` stays version 2.
  8. **The map:** the metro area drawn large, with a boxed inset for the two Pinal monitors
     (about 60 km south), each to its own scale with a scale bar. Dots carry the category's
     colour from the JSON, a dark outline (Moderate's yellow is about 1.1:1 on the page;
     WCAG 1.4.11 asks 3:1 for graphics) and a number matching the monitor table.
  9. **A browser check in CI** (#280): Playwright (Chromium) at 360 and 320 px asserts no
     horizontal scroll, axe-core scans for WCAG AA, and the screenshots are a CI artifact.
     Its own job, a required check.
- **Public data:** `track.json`, version 1, its own strict schema and the secret scan. It
  publishes persistence's score, so this supersedes D-087's "neither field goes public" for
  persistence; the private `score.json` is unchanged. CAMS's values go public with the
  credit its licence asks for, looked up when #279 is built.
- **Facts checked:**
  - the public files already carry each scored day's actuals, errors and MAE (D-042);
  - the pipeline may write any top-level `*.json` in the public bucket (`infra/iam.tf`), so
    `track.json` needs no IAM change;
  - the built table matches an independent ±15-day mean, written apart from `baselines`,
    on 3 monitors × 5 dates (1 January, 29 February, 1 March, 15 July, 31 December), to
    within 6e-15;
  - six planted mistakes (a non-leap year, no 2025 guard, a lookup by day of year, no sha
    check, an overwrite, a blank place allowed) each failed the tests.
- **Why:** the live record's line-up is the bottom line's (D-044), compared like for like.
  One definition of climatology, from the training period only, keeps the live baseline
  honest and the test year unread. A page with no third-party code keeps its CSP and its
  terms (D-025, D-036) simple to prove.
- **Alternatives (offered, not chosen):** persistence and CAMS now, or persistence only; a
  table rebuilt each run, or from 2019–2024 only; a `baselines.json` per day, or new
  `score.json` fields; pairwise or separate sets of days; a 14-day or a cumulative window; a
  CDN or a self-hosted library; optional coordinates staying version 2, or coordinates in
  `track.json`; one map at true scale, or a schematic; the browser check local only, or by
  hand as in D-036.
- **Status:** Active. Owner's choices, 2026-12-10. Refines D-036 (no chart library; the
  map's colours still come from the JSON) and D-044 (the page's live record); supersedes
  D-087's public line for persistence. The table: #278 (merged #281). `track.json` and
  version 3: #279 (merged #282; first published by the 2026-12-11 run).
  The browser check: #280 (D-098). The page: #31; its map D-101, its charts D-103.
  *Refined 2026-12-10 (#279, owner's choice, the recommended option):* a day in the window
  counts only if it has at least one common monitor-day, so a scored day without one
  (before CAMS saves began, or with no CAMS mean at any monitor) breaks the window, and a
  7-day point never rests on fewer days. Decided on coverage counts alone, no error looked
  at: of 19 scored days (2026-11-20 to 12-08, all persistence), the 6 before CAMS saves
  (11-20 to 11-25) have no common monitor-day and the 13 since have all 10. So persistence's
  line starts on 12-02; counting the empty days would have added 6 points (11-26 to 12-01)
  resting on 1 to 6 days. Offered, not chosen: count them; need 5 of the 7 days.
  *Applied 2026-12-16 (#366, D-114):* the live snapshot's comparisons use the same common set.
  *Corrected 2026-12-11 (#291, D-100):* "`track.json` needs no IAM change" held for the write
  only. `publish_track()` reads the key first, and without `s3:ListBucket` that read of a
  not-yet-written key returned 403, so the 12-11 run failed. D-100 adds the listing.

---

## D-098 · 2026-12-10 · The page's browser check: Playwright, axe-core, its own CI job (#280)

- **Decision (owner's choices, 2026-12-10, one at a time, each the recommended option):**
  1. **Tools:** `playwright` (1.65.3; 1.66.0 came out the same day, inside the 7-day wait,
     D-056) and `axe-playwright-python` (0.1.10, MIT), which bundles axe-core 4.14.1
     (MPL-2.0, unmodified), both in the `dev` group and pinned by `uv.lock`. No pytest plugin
     (nothing new loads into the core suite) and no committed copy of axe. The `browser`
     marker joins `tests/lstm_guard.py`: a test that loads Playwright without it fails.
  2. **Fixtures built by the pipeline:** `tests/browser/payloads.py` makes `latest.json` v3,
     `history.json` v2, `track.json` v1 and `drift/latest.json` v1 with `publish`'s, `track`'s
     and `weekly`'s own functions from synthetic private inputs. Each passes `check_public`,
     so a fixture can't drift from what the bucket gets. The inputs are the widest case: every
     category up to Hazardous and past AQI 500, a monitor with no forecast, more history days
     than the page shows, every drift input with several drifted.
  3. **Served from one local origin, strictly:** the Pages builder's three files
     (`PAGE_FILES`) byte for byte and the fixtures under `data/`, from `127.0.0.1`, opened with
     `?data=/data/`. The CSP is never bypassed; axe runs through `page.evaluate`, which the CSP
     doesn't govern. A request to any other origin is aborted and fails the test, so the live
     bucket is never read. A console error (Chromium logs a CSP refusal as one), a page error,
     an HTTP error or a page that never showed its content fails too.
  4. **axe:** WCAG 2.0 to 2.2 A and AA by tag (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`,
     `wcag22aa`; axe 4.14.1 has no `wcag22a`), at 360, 320 and 1280 px. **Every violation
     fails, whatever its impact.** "Incomplete" results go into the report, never fail. Named
     rules (`color-contrast`, `document-title`, `html-has-lang`, `list`) must have run, so a
     scan that ran nothing can't pass.
  5. **CI:** the job "Browser tests" installs the locked Playwright's headless shell each run
     (`--with-deps --only-shell chromium`), never cached (Playwright's CI docs, read
     2026-12-10: restoring takes about as long as downloading, and the system libraries can't
     be cached). It uploads `data/reports/browser/` (screenshots and axe reports) with
     `if: always()`, kept 14 days. The owner adds it to the "Protect main" ruleset.
  6. **Planted mistakes, both ways:** by hand once, in scratch copies of `site/` outside the
     repo (a 400 px box: 416 > 360 and > 320; an SVG `role="img"` with no name:
     `svg-img-alt`; `#b0b0b0` text on the notice: `color-contrast`), each failing the real
     tests. And committed self-tests (`test_checks_bite.py`) that plant an image with no alt
     text, an unnamed SVG, low-contrast text and a wide box in the loaded page's DOM, and assert
     the rule meant to catch each one names the planted element. They also check that an
     outside request is aborted and recorded and that a console error is recorded.
- **Viewport, not window:** Playwright sets the viewport in CSS pixels, so 320 px is real
  layout width; D-036's 360 px frame was needed only because headless Edge holds its window
  to a minimum width.
- **Found on today's page:** the wide tables' scroll boxes couldn't be reached by keyboard
  (`scrollable-region-focusable`, WCAG 2.1.1): at 320 px on this PC, and at 360, 320 and
  1280 px in CI (run 48697013304), whose Linux system font is wider. Owner's choice: its own
  issue (#284, merged as PR #285 before this one). Layout depends on the fonts installed, so
  CI's artifact, not a local run, shows what a Linux reader sees.
- **Why:** a check in a real browser catches what a reading of the files can't (layout width,
  computed contrast, keyboard reach), on every PR before #31 adds the map and charts. The
  pipeline's own builders keep the fixtures honest; self-tests by rule keep the checker from
  quietly passing everything.
- **Alternatives (offered, not chosen):** the `pytest-playwright` plugin; axe.min.js
  committed with a sha256 pin; committed JSON fixtures, or copies of the real files; a server
  with only the two checks, or `page.route` answering in memory; only serious and critical
  violations failing, or incomplete results failing too; a browser cache or Playwright's
  Docker image; planted mistakes by hand only, or self-tests only.
- **Status:** Active. Owner's choices, 2026-12-10. Refines D-097 item 9 (how the check is
  built) and D-036 (the 360 px screenshots by hand are now CI's).
  *Refined 2026-12-10 (D-099):* at 1280 px each table's scroll box must not overflow.

---

## D-099 · 2026-12-10 · No table scrolls inside its box on a desktop (#287)

- **Decision (owner's choices, 2026-12-10, one at a time, each the recommended option):**
  1. **The layout:** the category badges (`.chip`) and the number columns' headers (`th.num`)
     wrap at every width. Until now only the 32rem media query let them wrap. The numbers
     themselves stay on one line, and the bar column and the page's 42rem column are unchanged.
  2. **The check:** a `-m browser` test at 1280 px asserts that each shown `.scroll` box has
     `scrollWidth <= clientWidth`. The three boxes are pinned by the heading that names them,
     so a missing box fails rather than passes. A self-test plants an over-wide cell in the
     monitors table and asserts that only that box overflows. On a phone the tables still
     scroll inside their box (D-036); the page itself never scrolls sideways (D-098).
  3. **The red run on CI's fonts:** the test passes on this PC's Windows fonts, so it was
     committed alone and CI was dispatched on the branch (run 48702448334). There it failed
     only on the monitors box, 687 px of table in a 640 px box; the self-test passed.
- **Found:** on Linux, `system-ui` is DejaVu Sans, wider than Windows' font. Two cells that
  couldn't wrap, the "Unhealthy for Sensitive Groups" badge and the "PM2.5 (24-hour mean)"
  header, left the Monitor column as the only one that could shrink, and the table still
  overflowed. Each option was tried in memory with WSL's DejaVu fonts loaded into a staged
  copy of the page, which reproduced CI's 687 px. "Spare" is the box's width minus the table's
  min-content width, i.e. how much a wider font could add before it overflows again:

  | Option | 1280 px | Spare |
  | --- | --- | --- |
  | Today | overflows | none |
  | The bar column narrows to 3rem | overflows | none |
  | The bar column hidden on desktops too | fits | 33 px |
  | Only `th.num` wraps | fits | 32 px |
  | The page's column widened to 46rem | fits | 17 px |
  | Only the badges wrap | fits | 97 px |
  | **The badges and `th.num` wrap (chosen)** | **fits** | **176 px** |

  With the fix, the phone widths measure exactly as before (they already had this rule).
- **Why:** the most spare width of any option, so a wider font or a larger default size
  doesn't break it again; the CSS gets shorter; only the longest badge takes two lines, and
  the monitor names get the room they lost.
- **Alternatives (offered, not chosen):** only the badges wrap; the bar hidden on desktops;
  a wider column. For the red run: the PR opened red first, or a local DejaVu run only. For
  the record: a note on D-098's Status line only.
- **Status:** Active. Owner's choices, 2026-12-10. Refines D-036 (the monitor table's layout)
  and D-098 (the browser check).

## D-100 · 2026-12-11 · The pipeline may list the public bucket (#291, refines D-028)

- **Decision (owner's choice, 2026-12-11, the recommended option):** the pipeline role gets
  `s3:ListBucket` on the public bucket, with no condition. On that bucket it may now put `*.json`
  objects and list the bucket, nothing else. `infra/tests/storage.tftest.hcl` asserts exactly
  those two action and resource pairs, and that the listing has no condition. Anonymous readers
  still can't list it: the bucket policy grants them only `s3:GetObject` (D-028).
- **Found:** the 2026-12-11 06:00 daily run ended Failed on `track.json failed (AccessDenied)`.
  Every step before it succeeded. `publish_track()` reads `track.json` before writing it, and on
  the first publish the file didn't exist yet. Without `s3:ListBucket`, S3 answers a read of a
  missing key with 403 AccessDenied, not 404 NoSuchKey, and `S3Store.get` takes only
  `NoSuchKey` as "missing". The test fakes return "missing" for any absent key, so the suite
  couldn't see it. The same trap was met for the private `models/` pointer and fixed the same
  way (D-066).
- **Why:** it fixes the whole class (any read of a public key not yet written) with no code
  change, and the store reads the same on both buckets. Listing shows the pipeline nothing new,
  since every object there is public anyway.
- **Alternatives (offered, not chosen):** drop the read before the write and always put
  `track.json` (quicker, no apply, but any other public read keeps the trap); treat a 403 as
  "missing" in `S3Store.get` (rejected: it would hide a real denial).
- **Status:** Active. Owner's choice, 2026-12-11. Refines D-028 (the pipeline's rights on the
  public bucket). The owner applies it (infra/README.md).

## D-101 · 2026-12-11 · The page's map: plain, numbered by today's rank, a ring for no forecast (#31)

- **Decision (owner's choices, 2026-12-11, one at a time, each the recommended option):**
  1. **No basemap:** a plain panel with the numbered dots, a scale bar and a north mark. The
     monitor names already say where each one is, and no map data or licence is shipped.
     Pinal's monitors sit in a boxed inset with its own scale bar, captioned as Pinal County,
     south of the Phoenix area. The inset is found by the county in the AQS site ID (`021`),
     not by a latitude cut.
  2. **A dot's number is today's rank,** 1 = the highest PM2.5, the table's order (ties by
     site ID). It can change day to day; the table's name ties it back.
  3. **The number gets its own first column** in the monitor table, headed "Map" (read as "Map
     number" by screen readers).
  4. **A monitor with no forecast is a dashed grey ring** with no number. Its hover text says
     "no forecast today", and the key under the map explains the ring.
- **Built:** SVG drawn by the page's code (D-097), at the box's real pixel width and redrawn
  when that width changes, so the numbers stay 12 px on a phone. A flat projection at the
  points' middle latitude, one scale both ways, the east-west span filling the width. Each
  mark's hover text (an SVG `title`) gives its rank, name, PM2.5, AQI and category. Each view
  is `role="img"` with a label; the table is the text view.
- **Checks:** Node tests for the rank, the split, the projection (distances within 1%, north
  up, east right) and the scale bar's round length. Browser tests at 360, 320 and 1280 px:
  every dot's number names its table row, the ring has none, Pinal's two are in the inset, no
  two marks within 2 px. Five planted mistakes each failed them: ranks reversed, the wrong
  county, oversized dots, the table's number off by one, a hover naming the wrong thing.
- **Why:** each is the simplest choice that keeps the map honest and readable at 320 px.
- **Alternatives (offered, not chosen):** faint freeway lines from OpenStreetMap, or a few
  place labels; a fixed number per monitor; the number before the monitor's name; leaving a
  no-forecast monitor off the map.
- **Status:** Active, except decision 1 (no basemap) and the built detail "the east-west span
  filling the width": both superseded by D-102 (#296), 2026-12-11. Owner's choices, 2026-12-11.
  Refines D-097's decision 8 (the map).

---

## D-102 · 2026-12-11 · A faint Census basemap behind the page's map (#296, supersedes D-101's 1)

- **Decision (owner's choices, 2026-12-11, one at a time, each the recommended option):**
  1. **A basemap from US Census Bureau files,** shipped with the page as `site/basemap.json`:
     public domain, read from the page's own origin, so the CSP stays `'self'` plus the public
     bucket, and the browser check's "no outside request" still holds. Not OpenStreetMap data
     (ODbL credit and share-alike), not live tiles (a CSP opening, visitors' IPs to a third
     party), not a picture (it can't follow the redrawn width).
  2. **Its layers:** the main freeways (I-10, I-17, Loops 101 and 202), the Maricopa and Pinal
     county outlines, and six city names at the Census internal point (Phoenix, Glendale,
     Scottsdale, Tempe, Mesa, Casa Grande), each shown only where it fits. No city outlines.
  3. **Each view shows 5 km of ground beyond its outermost dots,** on every side. D-101's view
     ended at the dots, so the background showed only between them: no county line, an empty
     Pinal strip, at most one city name.
  4. **The county line isn't drawn.** With the 5 km margin it falls outside both views, and
     its only visible piece was a sliver under the phone view's scale bar that looked like a
     glitch. The outlines stay in the file and on the page, unstroked, for the in-county check;
     the caption names only the freeways and the city names.
- **Built:** `python -m airwatch.devtools.basemap` reads three files of the 2025 vintage
  (`tl_2025_04_prisecroads`, `cb_2025_us_county_500k`, `tl_2025_04_place`), each pinned by
  sha256, and refuses any other bytes. Lines are simplified (Douglas-Peucker, 0.0001°, about
  11 m) and rounded to 4 decimals; freeways are cut to a box around the monitors, and the county
  outlines are kept whole, so the page can test a point against them. The same files give the
  same bytes (`--check`). The page draws the file through the map's own projection, faintly and
  under every mark; a city name is tried at its point, then a line above or below, and is kept
  only inside the view and at least 14 px from every dot's centre. The scale bar, the north mark
  and the names get a halo of the panel colour. A basemap that fails to load, or of another
  version, leaves the map drawn as before, never held up. The caption credits the Census
  Bureau. `basemap.json` is a page file (`PAGE_FILES`), so it deploys with the page.
- **Checks:** Node tests on the real file: each of the ten monitors lies inside its own
  county's outline and no other, through the page's projection; the file stays under 64 KiB, in
  Arizona, of this page's version; the 5 km margin to scale on all four sides; the label rule;
  a failed or newer file. Browser tests at 360, 320 and 1280 px: the background sits under every
  mark, the county paths are never stroked, each dot's centre is inside its own county path
  (`isPointInFill`, which reads the shape, not its paint), every kept name clears the dots, the
  credit shows, no outside request. Python tests on small shapefiles
  for the builder, and property tests for its line rules. Five planted mistakes each failed
  them: latitude and longitude swapped, the counties swapped, the background over the dots,
  names allowed on dots, the margin dropped; a sixth, the county outline stroked, failed the
  browser check.
- **Why:** an area map gives a reader their bearings, at no cost to the page's rules. 5 km is the
  largest margin tried that kept every dot apart at 320 px: 8 km made two dots touch there.
- **Alternatives (offered, not chosen):** OpenStreetMap data; live tiles; keeping the plain
  panel. For the layers: city outlines, the Salt River, or county lines and names only. For the
  view: 8 km on wide screens and 5 km on phones; 8 km everywhere (dots touch at 320 px); the
  tight crop. For the county line: drawn only when a real piece is in view; a taller Pinal
  inset reaching it; leaving the sliver.
- **Status:** Active. Owner's choices, 2026-12-11. Supersedes D-101's decision 1 and its "the
  east-west span filling the width"; D-101's other decisions stand.

---

## D-103 · 2026-12-12 · The page's track-record charts: model days, 60 days, a folded table (#31)

- **Decision (owner's choices, 2026-12-12, one at a time, each the recommended option, before
  any live error was looked at):**
  1. **The issued line is drawn on model days only.** On a persistence-issued day the issued
     forecast *was* persistence's (checked as equal, not as values, on all 14 launch days and
     all 8 rolling points of the live `track.json`), so only persistence's own line is drawn
     there, and a shaded band marks each run of persistence-issued days on both charts.
  2. **The latest 60 calendar days,** ending at the last scored day. About 4 px a day at
     320 px; every day fits until the record passes 60, and the window is tested now, not added
     later. A day not scored stays a gap.
  3. **A spoken summary and a folded table** for each chart: the SVG is `role="img"` with a
     one-line label (its span, its days, the persistence-issued days), and a closed "The
     numbers behind this chart" holds a table of the same rows, newest first.
- **Built (the agent's, within existing rules):**
  - **Two sections,** each named by its own heading, so each table's scroll box is named by
    its section (#284): "How the forecasts have scored" (forecast against measured, city
    means, with each day's mean error as bars below, as chart 3 in D-092) and "Mean error over
    7 days, against three simple forecasts" (D-097's rolling MAE). A line or a bar breaks at a
    missing day, a change of forecaster or a missing value, never joining across. After a
    change of forecaster, a note says why the lines stop and the earliest day they restart.
  - **Emphasis, not categories:** the issued forecast in the page's blue (`#257de0`, the
    write-up's model colour), the three baselines in the page's own blue-greys (`#1e2a36`,
    `#4d5b69`, `#7b8794`), told apart by dash pattern; measured is a dashed dark line. The page
    rule that its own colours never look like an AQI category (hue 190 to 235 or grey) ruled
    out a four-hue palette: an orange, green or yellow line reads as a verdict here. Every line
    clears 3:1 on the page (WCAG 1.4.11), the bars 3.56:1.
  - **Hover:** a full-height column per day, its `title` giving that day's values.
  - **The line names have one home,** `TRACK_LINES` in `app.js`, which builds the keys, the
    rolling table's header and the hover text, so the HTML holds no forecaster's name or
    description (#224's rule).
  - **The CAMS credit, under its chart:** the Copernicus licence's notice for modified data
    (v1.2, November 2019, clause 5.1.2: "Contains modified Copernicus Atmosphere Monitoring
    Service information [Year]", the years of the days CAMS was compared on), its clause
    5.1.3 statement that neither the European Commission nor ECMWF is responsible, and a link
    to Open-Meteo beside the data (CC BY 4.0). Both read from the source on 2026-12-12. Hidden
    when no day has CAMS.
  - **A missing or unknown `track.json`** shows one line, and the rest of the page as before.
- **Checks:** Node tests for the window, the bands, the line segments, the note, the notice,
  the tables, the summaries, the axes and the date labels. Browser tests at 360, 320 and
  1280 px against a `track.json` built by `track.build` (a persistence launch, the model, an
  unscored day, 70 days): one hover column per shown day and point, the issued line on model
  days only and every baseline through both periods, no line across a gap, the band on the
  launch days, no two date labels overlapping, the credit, the opened tables fitting at
  1280 px, and the page without `track.json`. Six planted mistakes each failed them: the issued
  line on persistence days, the window a day too long, lines joined across a gap, the band cut
  short, the notice left off, crowded date labels. The gap plant first passed the browser
  check, because the fixture had no gap with points on both sides; the unscored day moved
  earlier, and it failed it.
- **Why:** each is the simplest choice that keeps the record honest (D-044's split, D-097's
  common days) and readable at 320 px.
- **Alternatives (offered, not chosen):** both lines overlapping on launch days; model days
  only; every scored day; the latest 30 days; a summary only; the table always shown.
- **Status:** Active. Owner's choices, 2026-12-12. Refines D-097 (the page's live record)
  and D-044 (the page's live charts).

---

## D-104 · 2026-12-12 · T26 is cut: live forecasts are not re-scored against AQS (#32)

- **Decision (owner's choice, 2026-12-12, against the agent's recommendation):**
  - **T26 is cut** before the cut line (D-014, D-050), not built. No job re-scores live
    forecasts against AQS, and the page shows only the AirNow score, labelled preliminary as
    now (D-025).
  - **The write-up reports it as "not evaluated"** (D-014's rule for a cut item), with the reason
    below. The AirNow-vs-AQS gap stays measured on history only (T22, D-077).
  - **D-025's obligation 2 is still met:** every analysis (training, CV, the 2025 test) uses
    AQS, and every live value is labelled preliminary. The guidelines ask for validated data
    "whenever possible", and for the live days it isn't available yet.
- **Why:** the owner's call that, in a learning project, a job with nothing to score before
  the freeze isn't worth its build. The deciding fact was measured first, read-only
  (`sampleData/bySite`, 2026, the project's own parser and 18-hour rule; dates and counts only):

  | Monitors | Agency | AQS data up to | Last change in AQS |
  | --- | --- | --- | --- |
  | 6 of 7 Maricopa sites | Maricopa County | 2026-09-30 | 2026-11-04 to 11-05 |
  | Phoenix JLG Supersite | ADEQ | 2026-09-30 | 2026-10-19 |
  | Casa Grande, Hidden Valley | Pinal County | 2026-06-30 | 2026-09-24 |
  | Durango Complex | Maricopa County | no 2026 rows (2025 ends 2025-12-22) | n/a |

  - The agencies post a whole quarter at once: about 3 to 5 weeks after its end for Maricopa
    and ADEQ, about 12 for Pinal (one quarter seen each; the last change can be later than the
    first post).
  - The first live forecast was for 2026-11-21, in Q4. At that pace its AQS data arrives about
    late January 2027 (Pinal about late March), after the research freeze (2026-12-23). Built
    now, the job would score nothing before the write-up.
  - The cut is by a data fact, not by any result: no score, AirNow or AQS, was looked at to
    make it (D-008, D-014).
- **Alternatives (offered, not chosen):**
  - Build the job now inside an existing deployment (the weekly drift run), proved on fakes and
    known history, the page saying "pending" until about February 2027 (the agent's
    recommendation).
  - Re-score history only, with no live job (overlaps T22's gap study).
- **Facts:** clock checked 2026-12-13 01:39 UTC (2026-12-12 19:39 CST). Durango Complex has live
  AirNow data but no 2026 AQS rows; that is a data-quality finding, not part of this cut.
- **Status:** Active. Owner's choice, 2026-12-12. Refines D-004 (its "re-score and show both
  scores"), D-013 (its AQS re-score), D-025 (obligation 2's "re-scored later") and D-042 (its
  "AQS re-score follows").
  *2026-12-14 (#305, D-106):* Durango's 2026 hours are in AQS under a temporary site ID,
  `04-013-2601`, to 2026-10-12. The cut stands: no live day (Q4) has AQS data yet.

---

## D-105 · 2026-12-12 · The check-in: the cut line stays Wed 2026-12-16 (#306)

- **Decision (owner's choice, 2026-12-12, the recommended option):** the cut line stays **Wed
  2026-12-16** and the research freeze **Wed 2026-12-23**. D-050's one move is not used, and
  can't be used later: the check-in was the only chance.
- **Why:** by progress, not by scores (D-050):
  - Everything on the cut line is settled: the TCN is evaluated (T21, D-076), the map and the
    charts are built (T25, D-101 to D-103), and AQS re-scoring is cut (T26, D-104).
  - What's still open in milestone C needs no extra time. #30 and #236 close after the
    first scheduled drift run (Mon 2026-12-14). #160 is fill-in and waits for a release
    lockable from 2026-12-18, which D-050 allows after the cut. #79 and #81 finish inside T27,
    after the freeze.
  - Keeping the dates keeps the delivery week whole (D-050's reason for moving the freeze with
    the cut line).
- **Alternatives (offered, not chosen):** move the cut line and the freeze later by up to a
  week (to 12-23 and 12-30).
- **Facts:** clock checked 2026-12-12 19:53 CST (2026-12-13 01:53 UTC). No test-period result
  has been read (D-008).
- **Status:** Active. Owner's choice, 2026-12-12. Settles D-050's check-in.

---

## D-106 · 2026-12-14 · Durango's AQS gap: a temporary site ID; 8 days skipped; a quarter check (#305)

- **The cause (read-only, AQS `monitors/bySite` and `monitors/byCounty`, AirNow's site list;
  codes and dates only):** from 2025-12-22 Maricopa County filed Durango Complex's hours under a
  second AQS site, "Temporary Durango Complex Site", `04-013-2601`. It is 0.05 km from
  `04-013-9812`, with the same instrument (POC 3), method (182) and agency (0643), and was open
  2025-12-22 to 2026-10-13. AQS has its hours from 2025-12-23 to 2026-10-12. AirNow kept
  reporting the site under `04-013-9812` and lists no `04-013-2601`. No other site of ours has
  a second ID: South Phoenix's 2025 gap (below) has no other POC, ID or parameter.
- **The effect on the 2025 test labels (box 2; the stored download of 2026-11-18, the project's
  18-hour rule; counts only, D-008):** 140 of 3,650 site-days have no AQS label.
  - Durango Complex: 25 missing, 10 of them 2025-12-22 to 12-31, the move. Under the
    temporary ID, 8 of the 9 days 12-23 to 12-31 are valid days; 12-22 has too few hours under
    either ID.
  - South Phoenix: 47 missing, 42 of them 2025-11-20 to 12-31. AQS still ends there today: an
    outage, not a second ID.
  - The rest: 0 to 34 per site, already in the report's `coverage_gap` months.
- **Decision (owner's choice, 2026-12-14, the recommended option):** T27 scores a site-day only
  where the site's own ID has an AQS label, as CV does (`cv.py`: a valid label). Durango's 8 days
  under the temporary ID are **skipped**, not borrowed, and the write-up names them, with South
  Phoenix's 42, as known gaps. The test's data path stays as built a week before the freeze.
- **Why:** 8 days beside 3,510 labelled site-days (0.2 %), set now from counts, before any 2025
  number is read. Borrowing would add an ID alias to the test's path for them.
- **Alternatives (offered, not chosen):** borrow the 8 days from `04-013-2601` through a tested
  alias (Durango from 2025-12-22 reads the temporary ID, POC 3 only).
- **The check (box 3):** a new reference rule, `aqs_quarter_missing` (coverage gaps, warn, no row
  excluded; `airwatch.validation.checks`): an AirNow-listed site with no AQS hours in a local
  calendar quarter, from its first AQS hour on, that another site of its agency (AQS's monitoring
  agency code, now read into `Monitor.agency_code`) has. A quarter no site of the agency has yet
  is the posting lag, not a finding. On the real download it names Durango for 2026-Q1 to Q3,
  and three older quarters (West Phoenix 2012-Q4, Tempe 2015-Q2 and Q3) that `coverage_gap`
  already shows as months with no hours. `coverage_gap` judges final years only, so it couldn't
  see 2026; this rule can.
- **Facts:** clock checked 2026-12-14 19:42 UTC (13:42 CST). No test-period result has been read
  (D-008): only label counts and dates.
- **Status:** Active. Owner's choice, 2026-12-14. Refines D-054 (a new reference rule) and
  explains D-104's Durango row. Applies D-008 (Frozen) unchanged: T27 scores labelled days.
  *2026-12-16 (#376, D-119):* the pages name the gaps by their dates, not their counts; no
  count reaches `results.json`.

---

## D-107 · 2026-12-15 · mutmut: nine more modules, and every module placed (#317)

- **Facts (2026-12-14 audit, before any run on these modules):** `only_mutate` held 58 of
  `src/`'s 79 modules. No decision left out the other 21: they were never added. All 21 run
  every line under the core suite (100 % line coverage; `watchdog/build.py` 92 %), so coverage
  can't tell their tests apart. #314 had just shown, in a mutated module, tests that ran a line
  without reading what it wrote.
- **Decision 1 (owner's choice, 2026-12-15, the recommended option of four):** nine modules join
  `only_mutate`, chosen by what they do, not by their coverage:
  - public output: `aqi.py` (the page's AQI number and colour), `observations/sites.py` (the
    site list, imported by 13 modules), `evaluation/names.py` (forecaster names on the page and
    charts), `docs_macros.py` (every number in the report, D-043);
  - the live daily path: `observations/aqs.py` (`daily_means`, the valid-day rule, in every
    daily run), `observations/metadata.py` (`fetch_json`, the retrying HTTP helper behind AQS,
    AirNow, CAMS and Open-Meteo), `weather/openmeteo.py` (`fetch_live`, the live weather
    forecast), `validation/report.py` (`build_report`, each day's validation report);
  - the write-up's guard: `devtools/docs_check.py` (no typed numbers in `docs/`, D-022).
- **Decision 2 (owner's choice, 2026-12-15, the recommended option of three):** every module
  in `src/` is placed. The other twelve are listed in `pyproject.toml`'s
  `[tool.airwatch.not_mutated]`, each with its reason (thin wrappers around mutated modules,
  finished downloads and one-off reports, repo tooling, one exception class, the logging setup
  whose UTC stamp has its own property test). `tests/unit/test_mutmut_config.py` fails on a
  module in neither list, in both, a listed path that doesn't exist, a reason under three words,
  or a function or class in an `__init__.py` (which the fence skips). Six planted slips, one of
  each kind and a new unplaced file, each failed its test.
- **Why:** the twelve left out do nothing a reader sees or the daily run depends on, beyond what
  their mutated callers already test. The fence turns "remember to add it" into a failing check,
  so a new module gets a decision in its own PR.
- **Alternatives (offered, not chosen):** the four public-output modules only; all 21; the nine
  without `docs_check.py`. For the fence: a written rule only, or none.
- **Survivors:** the first run on the nine is triaged like any per-change run (DEVELOPMENT.md):
  each killed by a test or explained in the journal.
- **Status:** Active. Owner's choices, 2026-12-15. Refines D-059's scope (D-048's tool and
  runner unchanged).

---

## D-108 · 2026-12-15 · The encoding guard: every test run has PEP 597's flag on (#322)

- **Facts (2026-12-14 and 12-15, #317's triage):** ten `encoding="utf-8"` mutants in
  `docs_macros` and `devtools/docs_check`, and four in `validation/report`'s `save_report`
  (28 and 30 on the JSON file, 45 and 47 on the Markdown file), survived as `encoding=None` or
  a dropped `encoding`. Linux's default is UTF-8, so mutmut, which runs only on Linux (D-048),
  can't kill them. This PC's is cp1252, where a planted one was killed by `µg/m³`. ruff's
  `PLW1514` runs only in preview mode. The flagged runs and a search on 2026-12-15 found nine
  text reads without an encoding: eight `subprocess(text=True)` calls (one in `src/`,
  `devtools/uv_lock_pr.py`; seven in `tests/`) and one `read_text()` in `tests/`.
- **Decision 1:** `PYTHONWARNDEFAULTENCODING=1` (PEP 597) is set for every CI job that runs
  pytest (job level: core, MLflow, LSTM, Evidently, browser) and for `mutmut.yml`'s job. A text
  open without an encoding then raises `EncodingWarning`, which the suite's `error` filter makes
  a failure, on Linux too. `tests/unit/test_encoding_guard.py` fails on a pytest job or a
  documented pytest command without it.
- **Decision 2 (owner's choice, 2026-12-15, the recommended option of three):** a run without
  the flag is a usage error before any test (`tests/encoding_guard.py`, loaded by
  `tests/conftest.py`), as a bad `SUITE_BUDGET_S` is (D-046). Locally the flag goes before each
  command, as DEVELOPMENT.md's pytest lines give it (PowerShell: set it for the session). It is
  never set for the whole PC. `mutmut run` starts pytest, so WSL's mutmut block exports it and
  SPEC.md's commands carry it; the test checks every such line in DEVELOPMENT.md, SPEC.md and
  the `delete-comment` skill (owner's ask, 2026-12-15).
- **Decision 3 (owner's choice, 2026-12-15, the recommended option of two):** #322's mutmut
  run covers `validation/report` with `docs_macros` and `devtools/docs_check`. The four
  `save_report` mutants above are expected killed; `"UTF-8"` (34, 51) stays equivalent.
  **Result** (GitHub run 49594482512, 2026-12-15, about 5 min): all nine `encoding=None` and
  dropped-`encoding` mutants killed (`docs_macros` 3, `docs_check` 2, `save_report` 28, 30,
  45, 47). The seven `encoding` mutants left are all `"UTF-8"`, equivalent everywhere
  (`docs_macros` 3, `docs_check`'s `check` 6 and 24, `save_report` 34 and 51).
- **Third-party warnings (D-029: scoped, not loosened):** nine `EncodingWarning`s from code we
  don't own are ignored by message, category and module only, each found by a run with the flag
  on 2026-12-15 (the core suite and all four marker jobs, on Windows). Seven open a text
  file without an encoding: axe-playwright's script load, botocore's config loader, matplotlib's
  font cache, nltk's `open` wrapper (reached through Evidently), Prefect's profile and logging
  readers, and the standard library's `zoneinfo` reading `tzdata`'s zone list. Two call
  `locale.getpreferredencoding()`: `regex` and torch's inductor (Windows only). Our own
  `EncodingWarning`s were fixed: `encoding="utf-8"` on the nine calls above.
- **Why:** the guard catches the mistake where the tests run, Linux included, instead of only on
  a Windows run with non-ASCII text. Refusing early names the missing variable in one line, where
  a single failing test among 2,400 is easy to read past. Setting it for the whole PC would print
  warnings from botocore in every AWS script and from other projects.
- **Alternatives (offered, not chosen):** the variable set for the Windows user and WSL's
  profile; one ordinary test asserting the flag. Not offered: ruff's `PLW1514` (preview only).
- **Status:** Active. Owner's choices, 2026-12-15. Its local route refined by D-109.
  *2026-12-15 (#338, owner's choice, the recommended option of two):* a tenth third-party
  ignore, in the same form: `joblib.externals.loky.backend.context`, whose CPU count opens
  `/sys/fs/cgroup/cpu.max` (or cgroup v1's quota files) without an encoding when the file
  exists. WSL's distro has its own cgroup namespace whose root is a child cgroup, so the file
  is there, and every forest fit with `n_jobs=-1` failed: mutmut's WSL stats pass stopped
  (D-048's fallback). GitHub's runner sits in the init namespace at the true root, which has
  no `cpu.max` (a probe run on 2026-12-15 found neither file), so CI never reaches the line.
  joblib 1.6.0 is the latest, and loky's `main` still has the bare `open`. A bare `open` planted
  in `validation/report.py` still failed the suite in WSL with the filter on.

---

## D-109 · 2026-12-15 · The encoding flag set by a PowerShell profile hook inside the project (#332)

- **Facts:** D-108 refuses a test run without `PYTHONWARNDEFAULTENCODING=1` and puts the flag
  before each local command, never for the whole PC. The owner asked not to type it each
  session. This PC had no PowerShell profile; its execution policy (`RemoteSigned`) runs one.
  With the flag on, a project script prints botocore's two-line `EncodingWarning` and runs on.
- **Decision (owner's choice, 2026-12-15, the recommended option of three):** a PowerShell 7
  profile hook, given in DEVELOPMENT.md's Checks section. Before each prompt it turns the flag on
  while the current folder is inside `~/code/pm25-forecast` and off outside it, clearing only a
  flag it set itself, and keeps whatever prompt was there before. The per-command prefix stays
  the documented route for Bash and WSL, and CI and `mutmut.yml` keep setting it themselves.
- **Checked (2026-12-15):** the DEVELOPMENT.md copy loaded alone into `pwsh -NoProfile`, and the
  installed profile: off at home, on in the project and a subfolder (Python's
  `sys.flags.warn_default_encoding` = 1), off in a look-alike `pm25-forecast-old`,
  `uv run pytest` passing without the prefix, off again on leaving.
- **Limits:** PowerShell 7 only; a one-line `cd` into the project followed by a test run misses
  it until the next prompt (the refusal says so); project scripts run there print botocore's
  warning.
- **Alternatives (offered, not chosen):** VS Code's `terminal.integrated.env.windows` (its
  terminals only); Claude Code's `.claude/settings.local.json` (agent commands only).
- **Status:** Active. Owner's choice, 2026-12-15. Refines D-108's local route.

---

## D-110 · 2026-12-15 · Untested only when pure wiring, the reason written beside it (#335)

- **Facts:** D-048's whole-list run (2026-12-09) left 1,514 `no tests` mutants, "never yet
  sorted": the command-line `main()`s and the real-service builders, each marked
  `# pragma: no cover  (real edges only)` and called "untested by design" in the journal. Some
  hold rules: `forecast/run.py` passes `publish=args.publish` (a mutant to `True` turns every
  manual run into a real publish), returns 1 on a crash or a fallback, and gives the private
  and public buckets to their stores; `drift_job._real_stores` returns them in that order.
  #240 tested `forecast/job.py`'s real edges offline, so "needs real AWS" no longer explains
  leaving one untested.
- **Decision (owner's direction in #335, 2026-12-15):** a function may stay untested only when
  it is pure wiring, and its pragma says why on the `def` line: `(pure wiring: <why>)`. A
  function that holds a rule (a dry-run or `--apply` default, an exit code, a bucket or key
  choice, a refusal) gets an offline test (fakes or moto, a frozen clock where time matters),
  shown failing under its mutant applied in memory before it is trusted. While an open issue
  still owes that test, the pragma says `(holds a rule: issue <n>)`. The reason holds no `#`,
  so the comment ban (D-037) still reads the line as a bare pragma.
- **The check:** `tests/unit/test_untested_reasons.py` fails on any `def` in `src/` marked
  `# pragma: no cover` without one of those two reasons. Lines that are not a `def` (the
  `__main__` guard, an unreachable `raise`) are out of its scope.
- **The sort (2026-12-15):** 13 items hold a rule; 10 functions and the 25 `__main__` guards
  are pure wiring. The list is in the journal's 2026-12-15 afternoon entry. Split by the
  owner's choice: the publish and `--apply` defaults and the bucket choices first (this
  entry's PR), then the exit codes and the watchdog's HTTP senders.
- **Alternatives:** keep "real edges only" and sort the mutants module by module under #316
  (leaves the publish default unguarded meanwhile); test every `main()`, wiring included (the
  research `main()`s run once on the owner's data, and their outputs are frozen).
- **Status:** Active. Owner's direction, 2026-12-15. Refines D-048 (what a `no tests` mutant
  may be left as).
  *2026-12-15 (#335 part 2):* items 9 to 13 tested; no `(holds a rule: …)` marker is left.

---

## D-111 · 2026-12-16 · mutmut per change; the whole list sorted once is enough (#363)

- **Facts:**
  - **The first whole-list sort paid off.** The 2026-12-09 run's leftovers found the safety
    rules inside `main()` (#335, from its `no tests`) and a time zone hidden by tidy test
    data (#316 part 4). Sorting its 542 survivors took #316 four sessions.
  - **Runs on new or changed modules keep finding gaps.** #317's nine new modules showed a
    zero-attempts path no test tried (#325).
  - **#350's second whole-list sort found nothing new.** It sorted 716 names after a
    210-minute run on GitHub:
    - no bug in `src/`;
    - 99 kills, most of them a message's wording pinned exactly;
    - 299 equivalents and 82 help-text changes, each explained one by one;
    - 223 names already in the records.
  - **Some of the cost was overhead.** Three issues kept mutmut itself running (#332, #338,
    #342), and one changed no behaviour (#321).
- **Decision (owner's agreement, 2026-12-16, after #350):**
  1. **The per-change run stays:** D-048's rule, unchanged. mutmut runs on the modules a PR
     touches, before its merge, and each survivor is killed or explained.
  2. **No second whole-list run and full sort before go-live.** If one is ever run, sort only the
     names new since #350's record (the journal's 2026-12-15 late night (5) entry). Explain
     equivalents by kind ("an encoding name's spelling", "help text"), not one by one.
  3. **No test that pins a message's exact wording only to kill a mutant.** The exception is
     text something reads: an alert email, or a refusal a caller or test matches on. A kill
     that needs a new scenario (another time zone, a short answer, a second instrument) is
     the kind worth writing.
- **Why:**
  - A survivor is a question: "would any test notice this?" On new code, or the first time
    the whole project is asked, the answer is often "no, and it should". Asked again once
    those are fixed, it is mostly "no, because the change can't matter", and answering that
    by name costs sessions and protects nothing.
  - Pinned wording makes every rewording a test change, and guards only the words.
- **Alternatives:**
  - **A whole-list run at each phase end, fully sorted:** #350's result says a repeat no
    longer pays.
  - **Drop mutmut altogether:** the per-change runs still find real gaps, cheaply (10 to 30
    min on GitHub).
  - **A survivor budget that fails CI:** mutmut stays on demand and never blocking (D-048).
- **Status:** Active. Owner's agreement, 2026-12-16. Refines D-048 (when to run mutmut, and
  how to sort what survives).

---

## D-112 · 2026-12-16 · T27's single read: its gate, its scope, its inputs, a proof on 2024 (#33)

- **Decision (owner's choices, 2026-12-16, each the recommended option, before any 2025 number):**
  1. **The freeze flag:** the typed `--test-read-2025`, and the date in America/Chicago on or
     after 2026-12-23 (D-014's day, `final_test.FREEZE_DAY`). Both are checked before anything
     is read or written.
  2. **The marker:** write-once (S3's conditional write, `storage.create_if_absent`) in the
     private bucket, under `reports/test-read/2025/`. `started.json` is written before any 2025
     row is read, `finished.json` once every output is in `results/`. Each holds the time, the
     commit and a retry's D-entry, never a score.
  3. **After a crash:** with `started.json` and no `finished.json`, the read is refused. One
     retry is possible, through a new D-entry (newer than D-112, in this file) and
     `--retry-after-crash D-NNN`, and only while no output file holds a test value; its own
     `retry.json` is write-once, so there is one at most.
  4. **The scope:** the headline model and the three baselines, each comparison with D-045's
     interval and verdict. The other five variants keep their CV scores only. #33's third box
     was reworded to say so.
  5. **The proof on 2024, before the freeze:**
     - (a) a model file fitted for fold 2024 (`final_fit --reproduce 2024 --save`), scored by the
       test's own code, matches CV's fold-2024 row count and MAE (to 1e-9) for the headline,
       persistence and climatology, and on CAMS's rows for the headline and CAMS;
     - (b) the test's feature path, built for 2024, equals T22's `gfs-2024.parquet`;
     - (c) the bootstrap repeats exactly.

     #33 gained a box for it.
- **Applied from earlier decisions (no new choice):**
  - The 2025 feature table is built only inside `final_test`, after the marker (D-008): its
    D-1 means are 2025 observations.
  - Scored as CV scores (D-065): the exam rows (a label and a D-1 mean); CAMS's rows, the exam
    rows with a CAMS mean; climatology from the development labels up to 2024-12-30, the gap
    day. A site-day without its own ID's label is counted, never scored (D-106).
  - Chart 2 uses the exam rows; chart 4 uses CAMS's rows, since D-092 refuses a blank there
    and D-065 never compares forecasters on different rows.
  - Inputs as issued (D-007): the archived GFS forecasts, with a 28-day lead-in (the longest
    window in D-075's and D-076's grids), so January's windows hold GFS days, as live ones do.
    Weather and CAMS are stored by UTC year, so 2026's parts are read too, cut at the end of
    2025-12-31 local time: that day gets the full forecast the live run would have had. CV's
    2024-12-31 lacked those hours only because the development cut kept 2025's parts shut;
    every earlier 31 December was whole. AQS parts follow local time, so only 2025's is read.
  - The model scored is the promoted one (the pointer's bytes, D-066, D-084), checked against
    D-010's headline before the marker. A tracked file with uncommitted changes stops the read,
    so the marker's commit names the code that ran.
- **Facts (2026-12-16):** every 2025 input is already in the private bucket (AQS, the GFS
  archive and CAMS were downloaded through November 2026). The loaders (`history.load_inputs`,
  `run_cv.load_labels`, `run_cv.load_cams`, `labels`) now take a last day, and refuse any part
  or day after 2024 without T27's key, before reading. `results.json`'s `test_vs` takes a
  comparison all null or all filled; `live` stays null until T29.
- **Why:** two conditions mean a typed command alone can't read early. A write-once marker in
  the versioned private bucket survives a lost local folder, and a removal stays visible. A
  retry is honest only while no number has reached anyone. The schema, the charts and the final
  fit were built for the one chosen model, and six test numbers side by side invite choosing
  again on the test. The proof makes the one real read the second run of tested code on real
  data, not the first.
- **Alternatives (offered, not chosen):** the typed argument alone; a committed flag file
  (D-091's rejected switch); a local or a committed marker; any crash losing the test; the
  marker written at the end; all six variants scored; a proof of the TCN's number only.
- **Status:** Active. 2026-12-16. Refines D-091 (the freeze flag and the marker it named) and
  D-080 (the test keys widened, as it planned); applies D-007, D-008 (**Frozen**, unchanged),
  D-045 (**Frozen**, unchanged), D-065, D-092 and D-106.
  *Refined 2026-12-16 (#369, D-115):* a retry's D-entry must also name the retry in its
  heading and be dated on or after the read's start in America/Chicago; the rest of point 3
  is unchanged.
  *Read 2026-12-23 (#33):* at the owner's go, started 10:45 CST (16:45 UTC) at `466db9d` and
  finished in one run, no retry; the 2024 proof had passed again that morning under the same
  lock. The 2025 test can't be read again.

---

## D-113 · 2026-12-16 · The weekly lock PR waits until the test read's results are merged (#33)

- **Facts:**
  - **The 2024 proof ran under today's `uv.lock`** (D-112, #367): five matches with CV to
    1e-9, on the branch and again on `main` (a8da4e9).
  - **Model numbers can move with library versions:** torch's kernels and numpy's summation
    order can change the last decimals, so a proof under one lock doesn't cover another.
  - **The weekly lock run** starts on Monday 12-21 at 08:00 Chicago (D-058). It opens or refreshes
    one PR (`deps/uv-lock-upgrade`), which the owner merges by hand (#114, #117, #119, #215, #310).
  - **The daily run installs from `requirements/prefect-run.txt`** on `main` (D-040), so a lock
    merge would also change the live run during T29's last days and its drill on 12-23.
- **Decision (owner's choice, 2026-12-16, the recommended option):**
  1. **The lock PR opens and runs its CI as usual,** but merges only after the test read's
     results PR (T27) has merged. A later Monday refreshes the same PR, which waits likewise.
  2. **The one exception is #160** (pytest-xdist, used only by the tests). Before its merge,
     the two `requirements/prefect-*.txt` exports are regenerated and must come out unchanged.
  3. **An urgent security fix** inside the hold follows DEVELOPMENT.md's urgent path, and the
     2024 proof (`final_test --proof`) is rerun on the new lock before the read.
- **Why:** the read should run under the exact versions the proof passed under. Holding needs
  no infrastructure change, and the weekly PR's CI still shows any breakage early.
- **Alternatives:**
  - **Skip Monday's run:** an infrastructure change, and the watchdog would email a failure.
  - **Merge as usual and prove again:** a failed proof would land on 12-21 or 12-22, just
    before the freeze.
- **Page:** process only.
- **Status:** Active until the test read's results PR merges. 2026-12-16. Refines D-027 and
  D-058 for one week.

---

## D-114 · 2026-12-16 · The live snapshot: as of 12-23, one common set, model days only (#366)

- **Facts (read 2026-12-17 01:30 UTC; dates, methods and counts only, no forecast, actual or
  score):**
  - **Records:** persistence issued 2026-11-20 to 12-09 (version 1 to 12-08, version 2 from
    12-09); the TCN from 12-10, one record a day since. The 12-22 run writes target day 12-23,
    the 14th TCN record.
  - **CAMS saves** from 11-26, all 10 monitors with all 24 hours on every day since.
  - **Scores:** one per day from 11-20 to 12-14, 10 monitors each, except 12-09 (9). Scores
    before 12-07 name no `method` (persistence, `track.method_of`). On 12-11 the TCN record's
    persistence block holds 9 forecasts, not 10.
  - **Day T is scored by the run on T+2** (`SETTLE_DAYS`, 06:0x CST = 12:0x UTC in December, no
    DST in the window): the 12-22 run scores 12-20, and target day 12-23 is scored by the
    Fri 12-25 run.
  - **T27's test year** compares persistence and climatology on the exam rows and CAMS on its
    own subset (`year_score.py`, D-112), as CAMS's stitched history has gaps (D-052).
- **Decision (owner's choices, 2026-12-16, one at a time, each the recommended option; no live
  number read):**
  1. **As of 2026-12-23,** the end of T29's window (D-044), built once after the Fri 12-25 run
     has scored 12-23, at the owner's go. All 14 TCN days.
  2. **One common set of monitor-days** for all three comparisons and for `live.model.mae`: the
     monitor-days where the TCN, persistence (from the record), CAMS (all 24 hours) and the
     frozen climatology table all have a value, as on the page (D-097; `track`'s rule, its one
     home). So each printed baseline MAE minus the model's MAE is the gap exactly.
  3. **The model's days** run from its first record (the first whose `method` is the headline
     model) to the as-of date. A day issued by anything else (a fallback to persistence) is left
     out of every live number and named, with a count, in the snapshot's report. A day without
     a record is an empty calendar day (D-078). A record without a score refuses the snapshot,
     naming the day: a later run's lookback scores it, then the snapshot runs. `days_scored`
     counts the model's days with at least one common monitor-day, the days its MAE rests on.
  4. **The launch period** is every persistence day before the model's first day (2026-11-20
     to 12-09), its MAE pooled over every monitor-day its scores hold, as chart 3's daily MAE.
     Nothing is compared there, so no common set and no interval. A launch record without a
     score refuses the snapshot, as in 3.
  5. **The write path:** the snapshot writes its report under `data/reports/live/`, and
     `results.build` fills `live` from it when present (nulls otherwise), its sha256 in
     `sources`. After the test read, a live-only write replaces just `live` and that checksum
     in the `results.json` on disk, and refuses unless every other key is identical to the file
     on disk: it can copy a test value through but never create one. A property test proves it.
     The interval and verdict are D-045's, on 2026 dates, so no key (D-091).
- **Why:** D-044's end of the window with every day it holds; the snapshot runs once, so a score
  a day late must stop it, not shorten it. One set of rows makes the printed numbers subtract
  to the gap and matches the page a reader clicks through to; the live CAMS save has no gaps,
  so the test year's separate CAMS rows aren't needed. The launch period has no rival to
  compare with, so its own rows lose nothing. The live-only write keeps the test read on 12-23
  without widening who may create a test value.
- **Alternatives (offered, not chosen):** as of 12-20 after the 12-22 run (11 days) or 12-22
  after the 12-24 run (13); T27's row sets, or the common set with the model's MAE on all rows;
  a missing score as an empty day, or a fallback day ending the window; the launch period on
  the common set (14 days) or without an MAE; holding the test read until after the snapshot,
  or a separate `results/live.json`.
- **Page:** `docs/live.md`, and the bottom line's live figures.
- **Status:** Active. 2026-12-16. Refines D-044 (the snapshot's date, rows and days), D-091
  (the live-only write) and applies D-097's common set and D-078's empty days. Taken once on
  2026-12-25 at 13:37 CST: all 14 model days scored, none left out, none empty.

---

## D-115 · 2026-12-16 · A retry's D-entry names the retry and is dated on or after the start (#369)

- **Facts (2026-12-16):** D-112's gate accepted any well-formed id newer than D-112 with a
  heading in this file. D-113's real heading, given to the gate as text, passed as a retry's
  entry (a test, before any code change; nothing was run on 2025). `started.json` already
  holds the start's `at_utc`. Headings here carry the issue zone's date (America/Chicago).
- **Decision (owner's choice, 2026-12-16, the recommended option):** after a crash, the
  entry named by `--retry-after-crash D-NNN` must, besides D-112's three checks:
  1. **name the retry:** its heading reads `## D-NNN · YYYY-MM-DD · Retry of the 2025 test
     read…` and ends with `(#33)`;
  2. **be dated on or after the start:** the heading's date is on or after the date of
     `started.json`'s `at_utc` in America/Chicago. A start marker that can't be read, or a
     heading date that isn't a real date, refuses the retry.

  The refusals keep D-112's order: flag, clock, `finished.json`, `started.json`, then the
  entry (malformed, not newer, missing, not naming the retry, dated before the start), then an
  output holding a test value, then the write-once `retry.json`.
- **Cases walked:** a crash before `started.json` needs no retry (a plain rerun opens the
  gate). An unrelated entry, even one written on the start's day (the drill falls on 12-23),
  is refused by 1. An entry naming the retry but written before the start is refused by 2,
  as is this entry. A retry entry superseded by a newer one: either id passes if it meets 1
  and 2. Two new entries: only the one naming the retry passes. Start and entry on the same
  Chicago day: accepted. A start at 21:00 CST on 12-23 (03:00 UTC on 12-24) with an entry
  dated 12-23: accepted, as the comparison is in Chicago, not UTC.
- **Why:** D-112's retry is honest only if its reasons were written down after the crash
  and for it. The heading says what the entry is about, the date says when; each alone lets
  through a case the other refuses.
- **Alternatives (offered, not chosen):** the heading alone; the date alone; the id being the
  file's newest entry (D-114 would pass today, and any later entry would block a real retry);
  leaving the gate as it was and recording why.
- **Page:** process only.
- **Status:** Active. 2026-12-16. Refines D-112 (point 3's D-entry); D-008 (**Frozen**) is
  unchanged: read once, by one script, in one place.

---

## D-116 · 2026-12-16 · v1 on one page of its own; nowhere else in the write-up (#34)

- **Facts (2026-12-16):** the 2025 repo was found with `gh repo list`, then read through a
  clone in a temporary folder with its remote removed. Nothing was pushed, and authors and
  e-mails were never read (`git blame -s`). The README's three claims (a random split, a model
  chosen on the test set, a "forecast" that only backfilled) each hold at a file, a line and a
  commit. Three more hold: the model saw only the date and the monitor's position, there was
  no baseline, and serving ignored the selector. No pin, Pages site, release or fork points to
  it, and nothing tracked here names it.
- **Decision (owner's choices, 2026-12-16):**
  1. **The evidence stays private:** a file under `notes/private/`, listed in
     `.git/info/exclude` like `LEARNING.md` and never committed (the recommended option).
  2. **v1 gets one page, `docs/v1.md`,** an eighth page in the nav (the owner's choice, against
     the recommended README section). The README and every other page name no earlier version
     unless it can't be avoided. A test allows `v1` or `v2` only on that page.
- **Why:** v1 was among the owner's first projects. Its lessons are worth one honest page, but
  repeating them on every page would make v1 the first impression, which is what D-002 set
  out to avoid. Keeping the evidence private lets the write-up's claims be checked without
  copying old code into a public repo.
- **Alternatives (offered, not chosen):** the evidence in a file outside the repo, in a public
  `notes/` file as paraphrase, or nowhere; v1's page as the README's section, or as a section
  of the models page.
- **Page:** `docs/v1.md`.
- **Status:** Active. 2026-12-16. Refines D-002 (where v1's prose lives) and D-044 (eight
  pages, not seven).

---

## D-117 · 2026-12-16 · Frozen sections drafted now; each page cites its decisions (#34)

- **Facts (2026-12-16 21:40 CST, 03:40 UTC 12-17):** in `results/results.json`, every design,
  CV, skew, validation and headline-model key is set. Every `test_vs.*`, `headline.test_mae`,
  `headline.skill_vs_persistence` and `live.*` key is null. The test is read on or after
  2026-12-23 (D-008, D-112), and the snapshot comes after the 12-25 run (D-114). Nothing on
  2025 was run or opened.
- **Decision (owner's choice, 2026-12-16, the recommended option):**
  1. **Draft every section whose results are frozen now:** the bottom line first, then the
     forecast, the data, the models page's CV, tuning and selection, how it runs, the limits
     and v1's page.
  2. **These stay skeletons until their results exist:** the models page's test result, the
     drill's outcome (#35, on 12-23) and the live record.
  3. **Verdict-neutral wording:** a pending result is shown only by its macro (a verdict,
     an MAE), never with an adjective or a sentence that assumes its direction. The prose then
     stays true whatever the read returns.
  4. **Each page cites every decision in its "Built on" column** (`notes/OUTLINE.md`). A test
     (`tests/unit/test_docs_outline.py`) checks this and was written before the prose. Pairs
     not yet cited are listed as strict expected failures, so the list can only shrink, and
     the test fails once one is cited and still listed. The test checks that a decision is
     cited, not that the page explains it; that stays a review.
- **Why:** design, CV and validation results can't change before the freeze, so prose about
  them won't move. Writing it now leaves only the test and live fill-ins after the read.
  Without point 3, a draft written before the read could claim a win the verdict doesn't
  give, and no check would see it, since the macro still resolves.
- **Alternatives (offered, not chosen):** draft only the design pages; draft only the bottom
  line and v1's page; draft nothing before 2026-12-23.
- **Page:** process only (the write-up's rules: `notes/STYLE.md`, `notes/OUTLINE.md`).
- **Status:** Active. 2026-12-16. Refines D-022 and D-044 (prose before the freeze, for
  frozen sections only). D-008 (**Frozen**) is unchanged.
  *Refined 2026-12-16 (#34, D-118):* point 4's check is by phrase, not ID; pages name no
  decision ID.

---

## D-118 · 2026-12-16 · Pages name no decision ID; a phrase proves each is covered (#34)

- **Facts (2026-12-16):** the drafted pages cited 72 decision IDs in brackets, such as "A win
  is a verdict, not a gap (D-045)". The report is published without `notes/`, so a reader
  can't look one up. D-117's test found coverage by those IDs.
- **Decision (owner's choices, 2026-12-16):**
  1. **No decision ID on any page of `docs/` or in the README** (the owner's ask). Each page
     says in words what was decided; DECISIONS.md keeps the IDs, the reasons and the
     alternatives. A test fails a page that holds an ID.
  2. **Coverage by phrase** (the recommended option): `tests/unit/test_docs_outline.py` holds,
     for each page and each decision in its OUTLINE row, a phrase the page must contain,
     matched with wrapping, emphasis and backticks flattened. Pairs not written yet stay
     strict expected failures, so the list can only shrink. A phrase shows that the decision
     is on the page; whether it is explained well stays a review.
- **Why:** an ID is a pointer only to someone with the log open, which no reader of the report
  has. A phrase checks the content itself, so a page that drops the explanation fails even if
  a heading survives.
- **Alternatives (offered, not chosen):** OUTLINE naming the heading that covers each decision,
  checked for existence; no automated check, box 4 by review only. IDs hidden in HTML comments
  weren't offered: the docs check counts digits there, and loosening it is ruled out.
- **Page:** process only (`notes/STYLE.md`, `notes/OUTLINE.md`).
- **Status:** Active. 2026-12-16. Refines D-117 (point 4) and the style sheet's rule from D-022
  that a page cites a decision by its ID.

---

## D-119 · 2026-12-16 · The pages' design figures from code, D-052's CAMS check, two left in words (#376)

- **Facts (2026-12-16 22:18 CST, 04:18 UTC 12-17; read only, nothing on 2025):**
  - Six figures the pages phrased around each have a constant that defines or enforces them:
    the valid day's hours (`observations.aqs.MIN_HOURS`, the labels' and the features' rule),
    the features (`features.build.FEATURE_COLUMNS`), the monitors
    (`observations.sites.TRAINING_SITES`), each family's grid (`training.tuning`'s six grids,
    the ones the tuners search), and the retrain rule's window and run
    (`monitoring.retrain.WINDOW_DAYS`, `STREAK_DAYS`).
  - D-052's gap is in `data/reports/cams_gap/cams-gap-2026-11-24.json`: live target days
    2026-04-03 to 2026-11-22, scored against AirNow. It reads nothing from 2025; no as-issued
    CAMS forecast from 2025 exists.
  - D-106's count of unlabelled 2025 site-days has no file: it came from a scratch script on
    the stored 2025 labels (journal, 2026-12-14). A recount reads 2025, which D-112's loaders
    refuse without T27's key. T27's read counts them (`scored.unlabelled`) but writes the count
    to no output.
  - Of SPEC's criterion 7, only the Prefect cap has a constant that enforces it
    (`watchdog.handler.ALERT_MINUTES`); the AWS cap is prose only.
- **Decision:**
  1. **Six design keys from the code** (the agent's, applying D-080's rule; no option asked):
     `design.valid_day_min_hours`, `features`, `monitors`, `grid_settings.<model>`,
     `retrain_window_days`, `retrain_run_days`, built by `results.design()`. A core test fails
     while the committed `results.json` disagrees with the code, so a changed constant can't
     leave the page stale.
  2. **`cams_check`** (the agent's, applying D-052): `first_day`, `last_day`, `monitor_days` and
     `mae_gap` (as issued minus stitched, two decimals) from the newest full report
     (`cams-gap-YYYY-MM-DD.json`; a 2-day timing run, `…-first2.json`, is never read), refused
     unless it starts on the first as-issued target day (`cams_gap.FIRST_TARGET`). Its sha256 is
     in `sources`.
  3. **D-106's count: no key** (owner's choice, the recommended option). The pages name both
     gaps by their dates (Durango from 2025-12-22, South Phoenix from 2025-11-20), not their
     counts; T27's code is unchanged.
  4. **The cost caps: no keys, both in words** (owner's choice, against the recommended Prefect
     key from `ALERT_MINUTES` with the AWS cap left in words).
- **Why:** a figure read from the constant that enforces it can't drift from what runs.
  D-052 asked the write-up to give the gap. A count from 2025 would come from a 2025 read or
  be typed, and both are ruled out. Changing the single read's outputs a week before it runs,
  after its proof, would add risk for one count.
- **Alternatives (offered, not chosen):** for D-106, a test-period key filled by T27's read;
  for the caps, the Prefect key with the AWS cap in words and an issue to codify the alarm, or
  a shared `costs` module holding both (it would change the watchdog's zip). Not offered:
  recounting 2025 now, or copying the D-entry's counts into a file.
- **Page:** data, forecast, models, how it runs, limits.
- **Status:** Active. 2026-12-16. Refines D-080 (more design keys, a new section) and applies
  D-052 (the gap on the pages). Differs from D-106 in one detail: its gaps are named by
  dates, not counts. D-008 and D-009 (**Frozen**) are unchanged.

---

## D-120 · 2026-12-18 · xdist 3.9.0's groups work, but run slower: by file stays (#160)

- **Facts (2026-12-18):**
  - **pytest-xdist 3.9.0** (PyPI, 2026-12-11 10:54 UTC; D-056's week passed 12-18 10:54 UTC)
    fixes groups under pytest 9 (pytest-xdist#1386), and a group added by an early hook before
    a later `-m` deselects (#1399), the shape of ours. The lock took it on 12-18; only
    pytest-xdist changed, and the three `requirements/*.txt` exports came out unchanged
    (D-113's exception).
  - **The check proved the fix both ways:** a group added by a `tryfirst` hook, with `-m`
    deselecting after it, ran on one worker under 3.9.0 (also 12 runs at once) and on both
    under 3.8.0 ("one group ran on ['gw0', 'gw1']").
  - **Modes measured** (12:16 to 12:27 CST, 18:16 to 18:27 UTC; owner's PC up 4.7 h, WSL and
    Docker stopped, background CPU about 11 %, VS Code open; 2,857 core tests; pytest's own
    times; one cold run each, then three rounds alternating which goes first):
    `loadfile` 74.03 / 75.75 / 77.55 s, median **75.75 s**; `loadgroup` with the `prefect`
    group 79.42 / 80.05 / 80.13 s, median **80.05 s**. `loadgroup` is **4.3 s slower**. Prefect's
    tests sit in four files, so by file at most four workers import it; scattering every other
    file's tests costs more than the one import saved.
  - **The suite's median is well past D-085's 50 s goal** (44.3 s on 2026-12-08), not caused
    by this change (both modes, the same tests). The owner chose not to pursue the goal
    further: no issue opened (2026-12-18).
- **Decision (owner's rule, fixed before the runs, the recommended option):** switch to
  `loadgroup` only if its median beats `loadfile`'s by 1 s or more (about 2 % of the suite,
  twice D-085's run-to-run spread); otherwise `loadfile` stays and the group hook and its check
  go, since `loadfile` ignores groups. An exact tie keeps `loadfile`. Applied: **`loadfile`
  stays; the `prefect` group and the scheduler check are deleted.** A test now fails if any
  file under `tests/` uses an xdist group, because under `loadfile` it would do nothing without
  a word, as groups did under 3.8.0.
- **Why:** measured, grouping costs time rather than saving it, and a hook that does nothing is
  code and a test protecting nothing. The 1 s gap prices in the simpler, incumbent setup.
- **Alternatives (offered, not chosen):** the same gap but keeping the hook and its check
  unused; whichever median is lower, however small the gap. Already closed by D-069: a
  workaround of our own, a pin on pytest.
- **Upstream report:** existing reports linked (#1386, #1407; D-069); nothing posted by us.
- **Page:** process only.
- **Status:** Active. 2026-12-18. Supersedes D-069 (its wait is over, its group removed);
  applies D-085's first point (the modes measured again; `loadfile` unchanged), D-056 and
  D-113's exception. D-085's 50 s goal is no longer pursued (owner, 2026-12-18; no issue).

---

## D-121 · 2026-12-30 · scikit-learn stays at the version that wrote the model file (#383)

- **Decision (owner's choice, 2026-12-30, the recommended option):** scikit-learn is capped below
  1.10 (`pyproject.toml`) until the served model is refitted. A test ties the installed version
  to the final model file's sha256 prefix, so a new file fails it until its own version is
  written down.
- **Facts (2026-12-30):** the promoted file holds two parts (D-082): PyTorch weights, plain
  numbers loaded with `weights_only`, and the input preparation, a scikit-learn pickle written by
  1.9.1. scikit-learn 1.10.0 (2026-12-10) loads it with an `InconsistentVersionWarning` for each
  of its six kinds of step: reading a pickle in another version is unsupported. The rule set
  before the run was no warning on load and no forecast moved by more than 0.001 µg/m³, on
  36,530 rows of 2015 to 2024, for the final file and fold 2024's:

  | Libraries | Largest difference | Warnings | Verdict |
  | --- | --- | --- | --- |
  | PyTorch 2.16.0, scikit-learn 1.10.0 | 0 | six kinds | fails |
  | PyTorch 2.16.0, scikit-learn 1.9.1 | 0 | none | passes |

- **Why:** equal forecasts today don't make the load supported tomorrow; a later release could
  refuse the file, and the daily run would fall back to persistence (D-084). Everything else in
  the weekly lock still moves.
- **Alternatives (offered, not chosen):** take 1.10.0 on the equal forecasts; the same cap plus
  an issue to save the preparation as plain numbers, which would end the tie.
- **Page:** process only.
- **Status:** Active, until the model is refitted. 2026-12-30. Refines D-084 (its libraries) and
  D-056 (one package held back from the weekly lock).

---

## D-122 · 2026-12-31 · The README in depth, its figures written from `results/` (#34)

- **Decision:**
  1. **The README becomes the project's full front page** (owner's ask, 2026-12-31): the result
     first, in plain words, then the method, the operations, the tests, the limits, the tools, a
     quickstart and a map of the repo.
  2. **It shows the headline figures** (the agent's, from point 1; the owner reviews it in the PR).
     GitHub renders no macros, so `airwatch.devtools.readme` writes its tables between markers from
     `results.json` and the bad-air chart's data. A core test fails on a stale table, or on a
     number typed outside them.
  3. **The quickstart's commands must all be in DEVELOPMENT.md,** their one home (D-043); a test
     checks it.
- **Why:** most readers of a repo open only its README. One that says to click through for the
  result loses them. Written tables keep the rule that no figure is typed.
- **Alternatives:** no figures, only links; figures typed by hand with a test comparing them (a
  second copy to edit at each change); a template file rendered into the README (a second README
  to keep in mind when editing).
- **Page:** the README.
- **Status:** Active. 2026-12-31. Refines D-022 (a short README) and D-044 (the README's reader:
  its opening and results for anyone, the rest technical). D-116 and D-118 apply unchanged: it
  names no earlier version and no decision ID.

---

## Open questions (to settle, then move into a D-entry)

- Further open items are listed in [SPEC.md](SPEC.md) § Open Questions.

Closed: Q-6 → D-030 (Phoenix, by the D-006 check). Q-1 → D-020. Q-2, Q-3, Q-5 → D-003.
Q-4 → D-003 and D-011.
