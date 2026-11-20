"""Features of the group-satisfaction model (owner: Silvia).

Shared by the training data (ml/generate_dataset.py) and the API Lambda
(backend/forecast.py), so the model always receives exactly the columns it
was trained with. The ORDER of the keys is the column order of the model:
never reorder, rename or insert keys without retraining.

Only uses information known BEFORE generating the itinerary (no label leakage).
"""

from itertools import combinations
from statistics import mean, median, pstdev

from places.categories import BUDGETS, CATEGORIES, PACES, PLACES_PER_DAY

# Cities of the training data (the seed). Other destinations get all city_* = 0.
TRAINING_CITIES = ["Barcelona", "London", "Rome"]


def build_features(destination, days, preferences, available_places):
    """destination: trip city · days: trip length · preferences: list of member
    preference dicts (interests, pace, budget, swipes) · available_places: how
    many candidate places the city has."""
    n = len(preferences)
    paces = [p.get("pace", "moderate") for p in preferences]
    budgets = [p.get("budget", "medium") for p in preferences]
    per_day = int(median(sorted(PLACES_PER_DAY.get(p, 4) for p in paces)))
    f = {
        "members": n,
        "days": days,
        "places_per_day": per_day,
        "activities": days * per_day,
        "available_places": available_places,
    }
    for city in TRAINING_CITIES:
        f[f"city_{city.lower()}"] = int(city.lower() == str(destination).lower())
    for b in BUDGETS:
        f[f"budget_{b}_share"] = round(sum(x == b for x in budgets) / n, 3)
    for p_ in PACES:
        f[f"pace_{p_}_share"] = round(sum(x == p_ for x in paces) / n, 3)

    vectors = [[float(p.get("interests", {}).get(c, 5)) for c in CATEGORIES] for p in preferences]
    for i, c in enumerate(CATEGORIES):
        col = [v[i] for v in vectors]
        f[f"{c}_mean"] = round(mean(col), 3)
        f[f"{c}_std"] = round(pstdev(col), 3)
        f[f"{c}_min"] = min(col)
    # How different the members are from each other (average pairwise distance)
    dists = [sum((a - b) ** 2 for a, b in zip(u, v)) ** 0.5 for u, v in combinations(vectors, 2)]
    f["interest_divergence"] = round(mean(dists), 3) if dists else 0.0
    f["max_interest_avg"] = round(mean(max(v) for v in vectors), 3)
    likes = [s["liked"] for p in preferences for s in p.get("swipes", [])]
    f["swipes_total"] = len(likes)
    f["swipes_like_share"] = round(sum(likes) / len(likes), 3) if likes else 0.5
    return f


def to_csv_row(features):
    """Payload for the SageMaker XGBoost container (text/csv, no label)."""
    return ",".join(str(v) for v in features.values())
