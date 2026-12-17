# Models and evaluation: which variants, how each was tuned, how the headline was chosen

!!! note "Draft"
    Cross-validation is final. The test result fills in after the single 2025 read; until then
    its numbers and charts read *(pending)*.

## The answer

The selection rule chose **{{ model_name(results.headline.model) }}**, on
{{ results.headline.reason }} (D-010, D-081).

### Models against the baselines

{{ chart("chart_models.json") }}

Rolling-origin cross-validation over {{ results.cv.first_year }}–{{ results.cv.last_year }}
(D-008), every forecaster on the same exam rows (D-065). Pooled MAE in µg/m³ (D-009); the
standard error is each model's own over the folds, a description only; skill is one minus
the model's MAE over persistence's.

| Forecaster | Mean CV MAE | Standard error | Skill vs persistence |
| --- | --- | --- | --- |
| {{ model_name("ridge", "short") }} | {{ results.cv.variants.ridge.mae }} | {{ results.cv.variants.ridge.mae_se }} | {{ results.cv.variants.ridge.skill }} |
| {{ model_name("forest", "short") }} | {{ results.cv.variants.forest.mae }} | {{ results.cv.variants.forest.mae_se }} | {{ results.cv.variants.forest.skill }} |
| {{ model_name("xgboost", "short") }} | {{ results.cv.variants.xgboost.mae }} | {{ results.cv.variants.xgboost.mae_se }} | {{ results.cv.variants.xgboost.skill }} |
| {{ model_name("lightgbm", "short") }} | {{ results.cv.variants.lightgbm.mae }} | {{ results.cv.variants.lightgbm.mae_se }} | {{ results.cv.variants.lightgbm.skill }} |
| {{ model_name("lstm", "short") }} | {{ results.cv.variants.lstm.mae }} | {{ results.cv.variants.lstm.mae_se }} | {{ results.cv.variants.lstm.skill }} |
| {{ model_name("tcn", "short") }} | {{ results.cv.variants.tcn.mae }} | {{ results.cv.variants.tcn.mae_se }} | {{ results.cv.variants.tcn.skill }} |
| {{ model_name("persistence", "short") }} | {{ results.cv.baselines.persistence.mae }} | | |
| {{ model_name("climatology", "short") }} | {{ results.cv.baselines.climatology.mae }} | | |

CAMS's history starts in 2022, so it is compared on its own table: the exam rows from
{{ results.cv.cams_rows.first_year }} to {{ results.cv.cams_rows.last_year }} that also have a
CAMS daily mean, with every forecaster re-scored on exactly those rows.

| Forecaster | MAE on CAMS's rows |
| --- | --- |
| {{ model_name("ridge", "short") }} | {{ results.cv.cams_rows.variants.ridge.mae }} |
| {{ model_name("forest", "short") }} | {{ results.cv.cams_rows.variants.forest.mae }} |
| {{ model_name("xgboost", "short") }} | {{ results.cv.cams_rows.variants.xgboost.mae }} |
| {{ model_name("lightgbm", "short") }} | {{ results.cv.cams_rows.variants.lightgbm.mae }} |
| {{ model_name("lstm", "short") }} | {{ results.cv.cams_rows.variants.lstm.mae }} |
| {{ model_name("tcn", "short") }} | {{ results.cv.cams_rows.variants.tcn.mae }} |
| {{ model_name("persistence", "short") }} | {{ results.cv.cams_rows.baselines.persistence.mae }} |
| {{ model_name("climatology", "short") }} | {{ results.cv.cams_rows.baselines.climatology.mae }} |
| {{ model_name("cams", "short") }} | {{ results.cv.cams_rows.baselines.cams.mae }} |

### The test result

On 2025, {{ model_name(results.headline.model, "short") }}'s MAE was
{{ results.headline.test_mae }} µg/m³, a skill of {{ results.headline.skill_vs_persistence }}
against persistence. Each comparison's gap, interval and verdict are on the
[bottom line](index.md). Only the headline model and the baselines are scored on 2025; the
other variants keep their CV scores alone, so the test can't become a second selection
(D-112).

#### Error by month

{{ chart("chart_months.json") }}

#### Bad-air days

{{ chart("chart_bad_air.json") }}

## How we know

**What every model sees (D-062).** One row per monitor and issue day, for the target D+1:
the monitor's PM2.5 history (recent daily means, a week's mean, the last day's highest hour
and its hour count), the weather over D+1, the calendar of D+1 (the season as a sine and
cosine, the day of the week, a fireworks-day flag) and the monitor's ID. Weather enters as
wind's east-west and north-south parts, never its angle. In test and live rows, nothing was
published at or after the issue time; training rows carry the reanalysis weather of D+1 in
place of its forecast (D-007), a skew measured below.

**The exam rows (D-065).** A monitor-day counts when its label is valid and its persistence
forecast exists, so every forecaster faces the same days. Climatology inside CV comes from
each fold's training rows only, a monitor's mean within a month-long window around the date.
Each fold drops its last training day as the gap.

**Tuning is nested in time (D-072).** For each validation year, each setting is scored on the
years just before it, each trained on everything earlier. The best setting is refitted on
all years before the validation year and scored on it. The validation year's own rows never
help choose its setting; on an exact tie, the more regularised setting wins.

- **Ridge and the random forest (D-072):** Ridge's penalty over a log grid; the forest's leaf
  size and features per split, with its number of trees fixed.
- **XGBoost and LightGBM (D-074):** matched grids of tree size, minimum rows per leaf and
  number of trees, at a fixed learning rate, with no row sampling and the monitor as a code.
- **The LSTM (D-075):** each monitor's last days of inputs as a window, never a later day;
  the window's length (a week to a month) and the hidden size are tuned; the latest training
  year decides when to stop, then a fresh model is refitted on all of it.
- **The TCN (D-076):** the same windows and training as the LSTM; only the network differs.
  Each block is a causal dilated filter, which at a given day reads only that day and earlier
  ones, so no forecast can see its own future. Window length and width are tuned.

**The rule, in full (D-010, D-073, D-081).** The leader has the lowest mean CV MAE. A
strictly simpler model ties it if their year-by-year difference averages within one paired
standard error; the paired error removes the swing all models share in a hard smoke year.
Among tied simpler models, the simplest rank wins, then the lower mean. A model of the
leader's own rank never displaces it. Here, the LSTM came within the paired error of the TCN
but is of the same rank, and no simpler model tied, so the TCN stood. Its margin over the
nearest simpler model was small, and switching to it after seeing the result would have been
an override, so the rule's choice was kept (D-081).

**The intervals (D-045, D-078).** On the test and live, each gap's interval comes from a
circular bootstrap over calendar-day blocks, scored as pooled MAE, with a fixed seed. A day
with no scored rows still counts as a day, so a block never joins days more than a week apart.

## How far to trust it

- **Training on forecasts instead (D-007, D-077).** A variant trained only on archived
  forecasts was declared up front and never eligible. On the same rows in the second half of
  2024, its MAE minus the main approach's, both on forecast weather, was
  {{ results.skew.forecast_trained_vs_main_mae_gap }} µg/m³ (positive: the main approach was
  closer). The variant had only the archive's short history, which the gap also holds.
- **CV's years differ.** Each year's MAE moves with its smoke season; the standard errors show
  how much, and the paired rule is built for it.
- **The test reads one model.** Its result says how the chosen model does, not whether another
  variant would have done better on 2025.

## Where to look next

- [The forecast](forecast.md): the split and the metric.
- [The data](data.md): the sources behind each feature.
- [Limits and next steps](limits.md): what would change the answer.
