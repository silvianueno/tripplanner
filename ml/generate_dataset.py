"""Synthetic training data for the SageMaker model (owner: Silvia).

Question the model answers:
    "Before generating the itinerary, how satisfied will the LEAST satisfied
     member of this group be?"  -> min_member_satisfaction (0..1)

We have no real users yet, so we simulate thousands of groups and run them
through OUR OWN scoring pipeline (scoring/score.py + the seed places). The
label is exactly what worker.py writes to S3 analytics/ as
`min_member_satisfaction`, so once the app has real trips the same notebook
can be retrained on real data from Athena.

Usage (from the repo root):
    python ml/generate_dataset.py               # 3000 trips -> ml/data/
    python ml/generate_dataset.py --n 5000 --seed 7
"""

import argparse
import csv
import json
import random
import sys
from itertools import combinations
from pathlib import Path
from statistics import mean, median, pstdev

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from places.categories import BUDGETS, CATEGORIES, PACES, PLACES_PER_DAY  # noqa: E402
from scoring.score import score  # noqa: E402

SEED_DIR = ROOT / "places" / "seed"
OUT_DIR = Path(__file__).resolve().parent / "data"

# Traveller "personalities" so the simulated groups look like real ones
# (a foodie and a party animal disagree more than two culture lovers).
ARCHETYPES = {
    "foodie": {"food": 9, "local_experience": 8, "nightlife": 5},
    "culture": {"culture_museums": 9, "history_landmarks": 9, "local_experience": 6},
    "party": {"nightlife": 9, "food": 7, "beaches": 7, "culture_museums": 2},
    "beach_nature": {"beaches": 9, "nature_outdoors": 9, "history_landmarks": 3},
    "shopper": {"shopping": 9, "food": 6, "nature_outdoors": 3},
    "all_rounder": {},
}


def load_cities():
    cities = {}
    for path in sorted(SEED_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        cities[data["destination"]] = data["places"]
    if not cities:
        raise SystemExit(f"No seed files found in {SEED_DIR}")
    return cities


def random_member(rng, idx, places):
    archetype = rng.choice(list(ARCHETYPES))
    base = ARCHETYPES[archetype]
    interests = {}
    for c in CATEGORIES:
        centre = base.get(c, 5)
        interests[c] = float(max(0, min(10, round(rng.gauss(centre, 2)))))
    # A few swipes, liked with a probability that follows the member's interest
    swipes = []
    for p in rng.sample(places, k=min(len(places), rng.randint(0, 8))):
        swipes.append({"placeId": p["id"], "liked": rng.random() < interests[p["category"]] / 10})
    return {
        "memberId": f"m{idx}",
        "interests": interests,
        "pace": rng.choice(PACES),
        "budget": rng.choices(BUDGETS, weights=[3, 5, 2])[0],
        "swipes": swipes,
    }


def build_features(destination, days, preferences, cities):
    """Numeric features known BEFORE generation (no label leakage).

    The same function can be reused later to score a real trip.
    """
    n = len(preferences)
    per_day = int(median(sorted(PLACES_PER_DAY[p["pace"]] for p in preferences)))
    f = {
        "members": n,
        "days": days,
        "places_per_day": per_day,
        "activities": days * per_day,
        "available_places": len(cities[destination]),
    }
    for city in sorted(cities):
        f[f"city_{city.lower()}"] = int(city == destination)
    for b in BUDGETS:
        f[f"budget_{b}_share"] = round(sum(p["budget"] == b for p in preferences) / n, 3)
    for p_ in PACES:
        f[f"pace_{p_}_share"] = round(sum(p["pace"] == p_ for p in preferences) / n, 3)

    vectors = [[p["interests"][c] for c in CATEGORIES] for p in preferences]
    for i, c in enumerate(CATEGORIES):
        col = [v[i] for v in vectors]
        f[f"{c}_mean"] = round(mean(col), 3)
        f[f"{c}_std"] = round(pstdev(col), 3)
        f[f"{c}_min"] = min(col)
    # How different the members are from each other (average pairwise distance)
    dists = [sum((a - b) ** 2 for a, b in zip(u, v)) ** 0.5 for u, v in combinations(vectors, 2)]
    f["interest_divergence"] = round(mean(dists), 3)
    f["max_interest_avg"] = round(mean(max(v) for v in vectors), 3)
    likes = [s["liked"] for p in preferences for s in p.get("swipes", [])]
    f["swipes_total"] = len(likes)
    f["swipes_like_share"] = round(sum(likes) / len(likes), 3) if likes else 0.5
    return f


def simulate_trip(rng, cities):
    destination = rng.choice(sorted(cities))
    places = cities[destination]
    days = rng.randint(1, 7)
    preferences = [random_member(rng, i, places) for i in range(rng.randint(2, 6))]
    features = build_features(destination, days, preferences, cities)
    result = score(places, preferences, max_places=features["activities"])
    label = min(result["memberSatisfaction"].values())
    return label, features


def write_sagemaker_csv(path, rows, with_label=True):
    """SageMaker built-in XGBoost format: no header, label in the FIRST column."""
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        for label, feats in rows:
            values = list(feats.values())
            w.writerow([label, *values] if with_label else values)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000, help="number of simulated trips")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    cities = load_cities()
    rows = [simulate_trip(rng, cities) for _ in range(args.n)]
    rng.shuffle(rows)

    n_train, n_val = int(0.7 * len(rows)), int(0.15 * len(rows))
    train, val, test = rows[:n_train], rows[n_train:n_train + n_val], rows[n_train + n_val:]

    OUT_DIR.mkdir(exist_ok=True)
    feature_names = list(rows[0][1])
    # Human-readable copy (with header) for the report / Excel / Athena
    with (OUT_DIR / "dataset.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["min_member_satisfaction", *feature_names])
        for label, feats in rows:
            w.writerow([label, *feats.values()])
    write_sagemaker_csv(OUT_DIR / "train.csv", train)
    write_sagemaker_csv(OUT_DIR / "validation.csv", val)
    write_sagemaker_csv(OUT_DIR / "test.csv", test)
    write_sagemaker_csv(OUT_DIR / "test_features.csv", test, with_label=False)
    (OUT_DIR / "feature_names.json").write_text(json.dumps(feature_names, indent=1))

    labels = [r[0] for r in rows]
    print(f"{len(rows)} trips from {sorted(cities)} -> {OUT_DIR}")
    print(f"train={len(train)} validation={len(val)} test={len(test)} features={len(feature_names)}")
    print(f"min_member_satisfaction: mean={mean(labels):.3f} min={min(labels):.3f} max={max(labels):.3f}")


if __name__ == "__main__":
    main()
