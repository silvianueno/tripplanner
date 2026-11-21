# ml/ — Machine learning with Amazon SageMaker

**In the app today: traveller profiles (K-Means)**, in `ml/profiles/`. See `PERFILES_SAGEMAKER.md`
at the repo root. The group-satisfaction model below is kept as an experiment and is switched off
(`enable_satisfaction_model = false`).

---

## Experiment: group satisfaction prediction

**Question:** before generating an itinerary, how satisfied will the *least satisfied* member of the group be?
Target = `min_member_satisfaction` (0–1), the same field `worker.py` already writes to `S3 analytics/`.

| Step | Service | File |
|---|---|---|
| Simulate 3,000 trips through our own `scoring/score.py` + seed places | Python (local / notebook) | `generate_dataset.py` |
| Upload train / validation / test to S3 | S3 | notebook §3 |
| Train the **built-in XGBoost** algorithm | SageMaker Training job | notebook §4 |
| Register the model | SageMaker Model | notebook §5 |
| Predict the test set, results to S3 | SageMaker **Batch Transform** | notebook §6 |
| Evaluate vs. a "predict the mean" baseline, feature importance | — | notebook §7–8 |
| (optional) Real-time prediction, then delete | SageMaker **Endpoint** | notebook §9 |

## Run it

1. In the AWS Academy console: **SageMaker AI → Notebooks → Notebook instances → Create**
   - Instance type `ml.t3.medium`, IAM role **LabRole**.
2. Open JupyterLab → *Git → Clone* the repo (or upload the repo folder).
3. Open `ml/sagemaker_satisfaction.ipynb` (kernel `conda_python3`) → *Run all*.
4. **Stop the notebook instance** when finished (it bills while running).

Locally, only the data step works without AWS: `python ml/generate_dataset.py`.

## Why it's designed this way

- **Synthetic data, real logic:** there are no real users yet, so labels come from running simulated groups through
  the production scoring code. With real trips, the same notebook can be retrained from the Athena `analytics` table.
- **No leakage:** features are only things known *before* generation (group size, days, pace/budget mix,
  per-category mean/std/min of interests, how different members' interests are, swipes).
- **Cost control:** training and Batch Transform shut down by themselves; the endpoint cell deletes the endpoint in a
  `finally` block. The last cell lists any endpoint still running.
- **boto3 instead of the SageMaker SDK:** preinstalled everywhere and stable across SDK major versions.

## In the app: SageMaker Serverless Inference

| Piece | File |
|---|---|
| Features shared by training and the Lambda (same 42 columns, same order) | `ml/features.py` |
| Train locally and package for the XGBoost container → `ml/model/model.tar.gz` | `ml/train_model.py` |
| S3 artifact → SageMaker Model → endpoint config with `serverless_config` → endpoint | `infra/sagemaker.tf` |
| API Lambda asks the model (timeout 10 s, cached, `None` on any error) | `backend/forecast.py` |
| `GET /trips/{id}` returns `satisfactionForecast` to the organiser when she can generate | `backend/api.py` |
| Warning above the Generate button | `frontend/app.js` |

Turned on with `enable_satisfaction_model = true` in `infra/terraform.tfvars` (default `false`:
the app behaves exactly as before, like `llm_mode = "mock"`). Serverless: no instance running
24 h, pay per request; the first call after a while can take a few seconds (cold start).

Retrain: `python ml/generate_dataset.py && python ml/train_model.py` (needs `xgboost==1.7.6`),
commit `ml/model/model.tar.gz`; Terraform creates a new model version and updates the endpoint.
