"""Train the traveller-profiles model (K-Means) and package it for SageMaker (owner: Silvia).

Why machine learning here: we do not write the profiles by hand. K-Means looks at how the
travellers' tastes actually combine (8 interests + pace + budget) and finds the groups of
similar travellers; we only name each group after the interests that stand out in it.

Data (cold start):
  * REAL answers exported from DynamoDB (ml/profiles/export_preferences.py -> ml/data/real_preferences.jsonl).
    They weigh REAL_WEIGHT times more than a simulated traveller.
  * While there are few real users, SIMULATED travellers fill the gap: each one has 1-3 random
    favourite categories (no hand-made profiles). As real answers grow, retraining moves the
    profiles towards reality. This is a known limitation, explained in the report.

Output (ml/model/):
  profiles.json         cluster centres + names (also used by local mode)
  profiles_metrics.json how the number of profiles was chosen
  profiles.tar.gz       profiles.json + code/inference.py -> S3 -> SageMaker Serverless (infra/profiles.tf)

Usage (from the repo root):
    pip install scikit-learn numpy
    python -m ml.profiles.export_preferences     # optional: real answers from AWS
    python -m ml.profiles.train
"""

import gzip
import json
import random
import tarfile
from pathlib import Path

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

from ml.profiles.inference import BUDGET_VALUE, CATEGORIES, FEATURES, PACE_VALUE, to_vector

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REAL_FILE = ROOT / "data" / "real_preferences.jsonl"
OUT = ROOT / "model"

N_TRAVELLERS = 1500        # total rows the model trains on (real + simulated)
REAL_WEIGHT = 5.0          # one real traveller counts as five simulated ones
K_RANGE = range(4, 9)      # number of profiles tried; the best silhouette wins
SEED = 42

# How each interest names a profile (first = main taste, second = "& ...")
LABELS = {
    "food": ("Foodie", "foodie", "🍝"),
    "culture_museums": ("Culture lover", "culture lover", "🎨"),
    "history_landmarks": ("History buff", "history buff", "🏛️"),
    "nightlife": ("Night owl", "night owl", "🌙"),
    "nature_outdoors": ("Nature lover", "nature lover", "🌳"),
    "beaches": ("Beach lover", "beach lover", "🏖️"),
    "shopping": ("Shopper", "shopper", "🛍️"),
    "local_experience": ("Local explorer", "local explorer", "🧭"),
}
STANDOUT = 6.5             # an interest names a profile if its centre is at least this high...
ABOVE_AVERAGE = 1.0        # ...and this much above the average traveller


def load_real():
    if not REAL_FILE.exists():
        return []
    rows = [json.loads(line) for line in REAL_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if isinstance(r.get("interests"), dict)]


def simulate(n, rng):
    people = []
    for _ in range(n):
        favourites = set(rng.sample(CATEGORIES, rng.choice([1, 2, 2, 3])))
        interests = {c: rng.randint(7, 10) if c in favourites else rng.randint(1, 6) for c in CATEGORIES}
        people.append({"interests": interests, "pace": rng.choice(list(PACE_VALUE)),
                       "budget": rng.choice(list(BUDGET_VALUE))})
    return people


def name_profile(raw_centre, average, taken):
    interests = dict(zip(CATEGORIES, raw_centre[:len(CATEGORIES)]))
    standouts = sorted((c for c in CATEGORIES
                        if interests[c] >= STANDOUT and interests[c] - average[c] >= ABOVE_AVERAGE),
                       key=lambda c: interests[c] - average[c], reverse=True)[:2]
    if not standouts:
        name, emoji = "All-rounder", "⚖️"
    else:
        name, _, emoji = LABELS[standouts[0]]
        if len(standouts) > 1:
            name += " & " + LABELS[standouts[1]][1]
    if name in taken:   # two clusters with the same tastes differ in pace or budget
        pace, budget = raw_centre[-2], raw_centre[-1]
        if abs(pace - 5) >= abs(budget - 5):
            name += " (relaxed)" if pace < 5 else " (intense)"
        else:
            name += " (on a budget)" if budget < 5 else " (premium)"
    if name in taken:
        name += f" {len(taken) + 1}"
    return name, emoji


def main():
    rng = random.Random(SEED)
    real = load_real()
    simulated = simulate(max(0, N_TRAVELLERS - len(real)), rng)
    people = real + simulated
    x = np.array([to_vector(p) for p in people])
    weights = np.array([REAL_WEIGHT] * len(real) + [1.0] * len(simulated))

    mean = np.average(x, axis=0, weights=weights)
    scale = np.sqrt(np.average((x - mean) ** 2, axis=0, weights=weights))
    scale[scale == 0] = 1.0
    z = (x - mean) / scale

    sample = np.random.RandomState(SEED).choice(len(z), size=min(1000, len(z)), replace=False)
    scores = {}
    for k in K_RANGE:
        labels = KMeans(n_clusters=k, n_init=10, random_state=SEED).fit_predict(z, sample_weight=weights)
        scores[k] = float(silhouette_score(z[sample], labels[sample]))
    k = max(scores, key=scores.get)
    km = KMeans(n_clusters=k, n_init=10, random_state=SEED).fit(z, sample_weight=weights)

    average = dict(zip(CATEGORIES, mean[:len(CATEGORIES)]))
    raw_centres = km.cluster_centers_ * scale + mean
    sizes = np.bincount(km.labels_, weights=weights, minlength=k)
    order = np.argsort(-sizes)            # profile 0 = the most common one
    profiles, taken = [], set()
    for new_id, c in enumerate(order):
        name, emoji = name_profile(raw_centres[c], average, taken)
        taken.add(name)
        profiles.append({
            "id": new_id, "name": name, "emoji": emoji,
            "share": round(float(sizes[c] / sizes.sum()), 3),
            "centre": [round(float(v), 5) for v in km.cluster_centers_[c]],
            "centreRaw": dict(zip(FEATURES, [round(float(v), 1) for v in raw_centres[c]])),
        })

    model = {"model": "traveller-profiles", "algorithm": "k-means",
             "features": FEATURES, "mean": [round(float(v), 5) for v in mean],
             "scale": [round(float(v), 5) for v in scale], "profiles": profiles}
    metrics = {"k": k, "silhouette_by_k": {str(kk): round(v, 3) for kk, v in scores.items()},
               "real_travellers": len(real), "simulated_travellers": len(simulated), "real_weight": REAL_WEIGHT,
               "profiles": [{"name": p["name"], "share": p["share"]} for p in profiles]}

    OUT.mkdir(exist_ok=True)
    (OUT / "profiles.json").write_text(json.dumps(model, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "profiles_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding="utf-8")
    with gzip.GzipFile(OUT / "profiles.tar.gz", "wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        # Fixed mtime/owner: the archive (and its hash in Terraform) only changes when the model changes
        for src, arc in [(OUT / "profiles.json", "profiles.json"), (HERE / "inference.py", "code/inference.py")]:
            info = tar.gettarinfo(str(src), arcname=arc)
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            with open(src, "rb") as fh:
                tar.addfile(info, fh)

    print(f"{k} profiles (silhouette {scores[k]:.3f}) from {len(real)} real + {len(simulated)} simulated travellers:")
    for p in profiles:
        print(f"  {p['emoji']}  {p['name']:<34} {p['share']:.0%}")


if __name__ == "__main__":
    main()
