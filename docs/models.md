# Models and evaluation: which variants, how each was tuned, how the headline was chosen

!!! note "Draft"
    Cross-validation and the test result are final. The live record has its own page.

## The answer

The selection rule chose **{{ model_name(results.headline.model) }}**, on
{{ results.headline.reason }}.

### Models against the baselines

{{ chart("chart_models.json") }}

Rolling-origin cross-validation over {{ results.cv.first_year }}–{{ results.cv.last_year }},
every forecaster on the same exam rows. Pooled MAE in µg/m³; the standard error is each
model's own over the folds, a description only; skill is one minus the model's MAE over
persistence's.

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
other variants keep their CV scores alone, so the test can't become a second selection.

#### Error by month

{{ chart("chart_months.json") }}

The model's error was below persistence's in each month. The lead is uneven: January, the worst
month for both, supplied about half of the year's gap.

#### Bad-air days

{{ chart("chart_bad_air.json") }}

The model called more of these days than any baseline and still missed over half. The count is
small, so a few days either way would move the share, and it has no interval. Recall also leaves
out false alarms.

## How we know

**What every model sees.** One row per monitor and issue day, for the target D+1, with
{{ results.design.features }} features: the monitor's PM2.5 history (recent daily means, a
week's mean, the last day's highest hour and its hour count), the weather over D+1, the
calendar of D+1 (the season as a sine and cosine, the day of the week, a fireworks-day flag)
and the monitor's ID. Weather enters as wind's east-west and north-south parts, never its
angle. In test and live rows, nothing was published at or after the issue time; training
rows carry the reanalysis weather of D+1 in place of its forecast, a skew measured below.

**The exam rows.** A monitor-day counts when its label is valid and its persistence
forecast exists, so every forecaster faces the same days. Climatology inside CV comes from
each fold's training rows only, a monitor's mean within a month-long window around the date.
Each fold drops its last training day as the gap.

**Tuning is nested in time.** For each validation year, each setting is scored on the
years just before it, each trained on everything earlier. The best setting is refitted on
all years before the validation year and scored on it. The validation year's own rows never
help choose its setting; on an exact tie, the more regularised setting wins.

- **Ridge and the random forest:** Ridge's penalty over a log grid of
  {{ results.design.grid_settings.ridge }} values; the forest's leaf size and features per
  split, {{ results.design.grid_settings.forest }} settings, with its number of trees fixed.
- **XGBoost and LightGBM:** matched grids of tree size, minimum rows per leaf and
  number of trees ({{ results.design.grid_settings.xgboost }} settings for XGBoost,
  {{ results.design.grid_settings.lightgbm }} for LightGBM), at a fixed learning rate, with no
  row sampling and the monitor as a code.
- **The LSTM:** each monitor's last days of inputs as a window, never a later day;
  the window's length (a week to a month) and the hidden size are tuned,
  {{ results.design.grid_settings.lstm }} settings; the latest training
  year decides when to stop, then a fresh model is refitted on all of it.
- **The TCN:** the same windows and training as the LSTM; only the network differs.
  Each block is a causal dilated filter, which at a given day reads only that day and earlier
  ones, so no forecast can see its own future. Window length and width are tuned,
  {{ results.design.grid_settings.tcn }} settings.

**The rule, in full.** The leader has the lowest mean CV MAE. A
strictly simpler model ties it if their year-by-year difference averages within one paired
standard error; the paired error removes the swing all models share in a hard smoke year.
Among tied simpler models, the simplest rank wins, then the lower mean. A model of the
leader's own rank never displaces it. Here, the LSTM came within the paired error of the TCN
but is of the same rank, and no simpler model tied, so the TCN stood. Its margin over the
nearest simpler model was small, and switching to it after seeing the result would have been
an override, so the rule's choice was kept.

**The intervals.** On the test and live, each gap's interval comes from a
circular bootstrap over calendar-day blocks, scored as pooled MAE, with a fixed seed. A day
with no scored rows still counts as a day, so a block never joins days more than a week apart.

## How far to trust it

- **Training on forecasts instead.** A variant trained only on archived
  forecasts was declared up front and never eligible. On the same rows in the second half of
  2024, its MAE minus the main approach's, both on forecast weather, was
  {{ results.skew.forecast_trained_vs_main_mae_gap }} µg/m³ (positive: the main approach was
  closer). The variant had only the archive's short history, which the gap also holds.
- **CV's years differ.** Each year's MAE moves with its smoke season; the standard errors show
  how much, and the paired rule is built for it.
- **Some winners sat at the edge of their grid.** In some years, tuning chose the largest or
  smallest value on offer for every family but ridge, so a wider grid might have done better.
  No grid was changed after its results.
- **The test reads one model.** Its result says how the chosen model does, not whether another
  variant would have done better on 2025.

## Where to look next

- [The forecast](forecast.md): the split and the metric.
- [The data](data.md): the sources behind each feature.
- [Limits and next steps](limits.md): what would change the answer.
