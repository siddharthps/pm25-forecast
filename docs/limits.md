# Limits and next steps: what would change the answer

!!! note "Draft"
    The limits are known before the test read; their sizes come from `results/results.json`.

## The answer

Each limit below either moves a number or bounds how far it reaches. None was adjusted for
after a result.

- **The test's CAMS bar is stronger than CAMS was live.** No as-issued CAMS forecast
  from 2025 survives, so the test scores the stitched history, which takes each hour from less
  than half a day ahead; a real forecast at 06:00 for D+1 looks more than a day ahead. On
  days in 2026, the as-issued forecast's MAE minus the stitched history's was
  {{ results.cams_check.mae_gap }} µg/m³ ([data](data.md)). CAMS's test score is never
  adjusted. A model that only ties CAMS on the test may still beat the CAMS a user could have
  had; the live record, which saves CAMS as issued each morning, is the fair comparison.
- **Predicted weather costs accuracy.** The model trains on reanalysis weather and forecasts
  with GFS. On a simpler model over the second half of 2024, that raised MAE by
  {{ results.skew.weather_forecast_vs_observed_mae_gap }} µg/m³ ([models](models.md)). The
  test and live scores already carry this cost; it estimates what better weather forecasts
  could recover.
- **Live scores are preliminary and were not re-scored.** Live forecasts are scored
  against AirNow. Re-scoring them against AQS's checked record was cut: the agencies post a
  quarter at a time, weeks to months after it ends, so no live day had its AQS data before the
  freeze. It is **not evaluated**. On history, the AirNow-to-AQS gap was
  {{ results.skew.airnow_vs_aqs_mae_gap }} µg/m³ ([data](data.md)).
- **The model's first live windows used stand-in inputs.** The model reads a window of
  past days, and the daily job keeps each day's feature rows once. The days before the first
  kept one were backfilled: AirNow's final values rather than what the morning run saw, and
  the archived GFS forecasts rather than the live ones. Those rows are marked, and they feed
  only the first live forecasts' windows.
- **Some test site-days have no label.** Durango Complex's hours from 2025-12-22 were
  filed under a temporary site ID, and South Phoenix has no label from 2025-11-20; other
  unlabelled days had too few hours. They are
  counted, not scored, so the test year covers slightly fewer site-days at the year's end.

## How we know

Each limit was found and sized during development, before the test was read: the CAMS check
on as-issued runs, the weather skew on 2024's monthly folds and the AirNow gap over
2019–2024 (both on the [models](models.md) and [data](data.md) pages), the AQS posting dates
read from the agencies' filings, and the test labels' counts from the stored
download.

## How far to trust it

**What this project doesn't do** (its spec's out-of-scope list):

- retrain and promote a model automatically: a promotion is a deliberate step;
- forecast more than one city, or other pollutants such as ozone;
- give a prediction interval for each forecast (the intervals here are on the gap between
  forecasters);
- run large models such as a Temporal Fusion Transformer, or serve a real-time API;
- re-score live days against AQS (above).

**What a team running it would add.** This is a one-person project; a service a team ran would
have:

- a second person reviewing each change, where automated checks stand in here;
- a staging copy of the pipeline, so a change runs on real inputs before production;
- on-call with an agreed service target, and a written review after each incident;
- a new model shadowing the live one for a while before it takes over, where here a promotion
  switches at once;
- service guarantees from the data providers, and a monitoring dashboard;
- more than one person who knows the system;
- cost and security sign-off.

**Testing effort is in proportion to risk.** The strictest tests guard the rules that must
never break: no input from after the issue time, at most one record a day, a test year read
once. Those have property tests on generated data and mutation testing; the rest has ordinary
tests ([how it runs](how-it-runs.md)).

## Where to look next

- [The data](data.md): the CAMS and AirNow checks in detail.
- [Models and evaluation](models.md): the weather skew and the selection.
- [How it runs](how-it-runs.md): the daily job, its checks and its tests.
