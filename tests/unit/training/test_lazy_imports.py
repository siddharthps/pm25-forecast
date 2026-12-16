"""The training modules load scikit-learn, XGBoost, LightGBM, MLflow and torch only when used.

Every test worker imports every test file while collecting, so a module-level import of these
libraries is paid by all 12 workers (about 4 s of the suite's wall time on 2026-12-03). A fresh
interpreter checks it: this process has already imported them. `training.tracking` is MLflow's
own module, imported only inside the functions that log (#23), so it isn't in the list. torch
(4.6 s) loads only to train the LSTM (#178, T20).
"""

import subprocess
import sys

HEAVY = ("sklearn", "xgboost", "lightgbm", "mlflow", "torch")
MODULES = (
    "airwatch.training.models",
    "airwatch.training.tuning",
    "airwatch.training.sequence",
    "airwatch.training.run_models",
    "airwatch.training.run_cv",
    "airwatch.training.registry",
    "airwatch.training.skew",
    "airwatch.training.airnow_gap",
    "airwatch.training.final_test",
    "airwatch.evaluation.year_score",
    "airwatch.features.issued",
)


def test_the_training_modules_load_the_heavy_libraries_only_to_build_a_model() -> None:
    """One fresh interpreter: nothing heavy after importing; scikit-learn and XGBoost after one
    model is built, so the first check can't pass by never seeing anything load."""
    lines = [
        "import sys",
        *(f"import {m}" for m in MODULES),
        f"print(','.join(m for m in {HEAVY!r} if m in sys.modules))",
        "airwatch.training.models.xgb(n_estimators=1, max_depth=1, min_child_weight=1)",
        "print('xgboost' in sys.modules and 'sklearn' in sys.modules)",
    ]
    out = subprocess.run(
        [sys.executable, "-c", "\n".join(lines)],
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=60,
    )
    assert out.stdout.splitlines() == ["", "True"]
