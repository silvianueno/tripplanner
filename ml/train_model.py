"""Train the group-satisfaction model and package it for SageMaker (owner: Silvia).

Produces ml/model/model.tar.gz with a single file "xgboost-model": the format the
SageMaker built-in XGBoost container (1.7-1) loads. Terraform (infra/sagemaker.tf)
uploads it to the data lake and serves it with SageMaker Serverless Inference.

Training is tiny (3,000 rows, seconds on a laptop), so it does not need a
SageMaker training job; the same hyperparameters are used in the notebook.

Usage (from the repo root):
    pip install "xgboost==1.7.6"          # same major/minor as the container
    python ml/generate_dataset.py         # -> ml/data/
    python ml/train_model.py              # -> ml/model/model.tar.gz
"""

import json
import tarfile
from pathlib import Path

import numpy as np
import xgboost as xgb

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
OUT = HERE / "model"

PARAMS = {"objective": "reg:squarederror", "eval_metric": "rmse",
          "max_depth": 5, "eta": 0.1, "subsample": 0.8, "seed": 42}


def load(name):
    rows = np.loadtxt(DATA / name, delimiter=",")
    return rows[:, 1:], rows[:, 0]       # label in the first column


def main():
    if not xgb.__version__.startswith("1.7."):
        raise SystemExit(f"Use xgboost 1.7.x (same as the SageMaker container), found {xgb.__version__}")
    x_tr, y_tr = load("train.csv")
    x_va, y_va = load("validation.csv")
    x_te, y_te = load("test.csv")

    booster = xgb.train(PARAMS, xgb.DMatrix(x_tr, label=y_tr), num_boost_round=300,
                        evals=[(xgb.DMatrix(x_va, label=y_va), "validation")],
                        early_stopping_rounds=20, verbose_eval=False)
    pred = booster.predict(xgb.DMatrix(x_te), iteration_range=(0, booster.best_iteration + 1))
    rmse = float(np.sqrt(np.mean((pred - y_te) ** 2)))
    baseline = float(np.sqrt(np.mean((y_tr.mean() - y_te) ** 2)))
    r2 = 1 - float(np.sum((pred - y_te) ** 2) / np.sum((y_te - y_te.mean()) ** 2))

    # Keep only the best trees so the container predicts exactly what we evaluated
    trees = booster.best_iteration + 1
    booster = booster[:trees]
    OUT.mkdir(exist_ok=True)
    model_file = OUT / "xgboost-model"
    booster.save_model(str(model_file))
    with tarfile.open(OUT / "model.tar.gz", "w:gz") as tar:
        tar.add(model_file, arcname="xgboost-model")
    model_file.unlink()

    metrics = {"rmse": round(rmse, 4), "baseline_rmse": round(baseline, 4), "r2": round(r2, 3),
               "trees": trees,
               "features": json.loads((DATA / "feature_names.json").read_text())}
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(f"Test RMSE {rmse:.4f} (baseline {baseline:.4f}) · R² {r2:.3f} -> {OUT / 'model.tar.gz'}")


if __name__ == "__main__":
    main()
