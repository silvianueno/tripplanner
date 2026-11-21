"""Assigns a traveller profile with the K-Means model (owner: Silvia).

ONE file, two uses:
  * SageMaker: it is packaged as code/inference.py inside ml/model/profiles.tar.gz and the
    official scikit-learn serving container calls model_fn / input_fn / predict_fn / output_fn.
  * Local mode and tests: backend/profiles.py imports it and runs the same code in-process.

Pure Python on purpose (no numpy / scikit-learn at inference time): the model is just the
cluster centres learned in training, and the container's library versions can never break it.

Request  (application/json): {"interests": {"food": 9, ...}, "pace": "moderate", "budget": "low"}
Response (application/json): {"profileId": 2, "name": "Foodie & night owl", "emoji": "🍝", "distance": 1.37}
"""

import json
import os

# Same encoding as training (ml/profiles/train.py). Pace and budget are put on the 0-10 scale
# of the interests so no feature dominates before standardisation.
CATEGORIES = ["food", "culture_museums", "history_landmarks", "nightlife",
              "nature_outdoors", "beaches", "shopping", "local_experience"]
PACE_VALUE = {"relaxed": 0.0, "moderate": 5.0, "intense": 10.0}
BUDGET_VALUE = {"low": 0.0, "medium": 5.0, "high": 10.0}
FEATURES = CATEGORIES + ["pace", "budget"]


def to_vector(prefs):
    """Preference dict -> list of 10 raw features (missing values = neutral 5)."""
    interests = prefs.get("interests") or {}
    vec = [float(interests.get(c, 5)) for c in CATEGORIES]
    vec.append(PACE_VALUE.get(prefs.get("pace"), 5.0))
    vec.append(BUDGET_VALUE.get(prefs.get("budget"), 5.0))
    return vec


def assign(model, prefs):
    """Nearest cluster centre in the standardised space (what K-Means.predict does)."""
    z = [(v - m) / s for v, m, s in zip(to_vector(prefs), model["mean"], model["scale"])]
    best, best_d = None, None
    for profile in model["profiles"]:
        d = sum((a - b) ** 2 for a, b in zip(z, profile["centre"])) ** 0.5
        if best_d is None or d < best_d:
            best, best_d = profile, d
    return {"profileId": best["id"], "name": best["name"], "emoji": best["emoji"], "distance": round(best_d, 3)}


# ------------------------------------------------------------------ SageMaker serving contract

def model_fn(model_dir):
    with open(os.path.join(model_dir, "profiles.json"), encoding="utf-8") as fh:
        return json.load(fh)


def input_fn(request_body, request_content_type="application/json"):
    if request_content_type != "application/json":
        raise ValueError(f"Unsupported content type {request_content_type}")
    if isinstance(request_body, (bytes, bytearray)):
        request_body = request_body.decode("utf-8")
    return json.loads(request_body)


def predict_fn(input_data, model):
    return assign(model, input_data)


def output_fn(prediction, accept="application/json"):
    # (body, content type): understood by both SageMaker serving toolkits
    return json.dumps(prediction, ensure_ascii=False), "application/json"
