"""Preference scoring and fair group selection (owner: Martina).

score(places, preferences, max_places) -> {
    "rankedPlaces": [{"placeId", "groupScore", "perMember": {memberId: 0..1}}],   # contract 3.3
    "conflicts":    [{"placeId", "lovedBy", "dislikedBy", "decision"}],          # contract 3.3
    "selectedPlaceIds": [...],          # extension: the chosen places, in priority order
    "memberSatisfaction": {memberId: 0..1},   # extension: avg score of each member over the selection
}

How one member scores one place (all values 0..1):
  1. interest   = interests[place.category] / 10           (questionnaire is 0..10)
  2. swipe      liked    -> 0.6 * interest + 0.4            (pulls towards 1)
                disliked -> 0.4 * interest                  (pushes towards 0)
  3. budget     expensive places are penalised for low / medium budgets
  4. free text  "must" keyword match +0.2, "avoid" match -0.3

Group score of a place = 0.5 * average + 0.5 * minimum  (not only the average,
so a place one person hates cannot win just because the others like it).

Fair selection (greedy, "take turns"): at every step we pick the place that
maximises  0.6 * groupScore + 0.4 * score_of_the_least_satisfied_member_so_far.
This is a practical version of "maximise the minimum satisfaction".
"""

import math
from statistics import mean

from places.categories import KEYWORDS_TO_CATEGORY

LOVE_THRESHOLD = 0.7         # >= 7/10 interest (or a "like" swipe) = loves it
DISLIKE_THRESHOLD = 0.25     # <= 2.5/10 interest (or a "dislike" swipe) = dislikes it
GROUP_WEIGHT = 0.6           # weight of the group score in each selection step
FAIRNESS_WEIGHT = 0.4        # weight of the least satisfied member
MAX_CATEGORY_SHARE = 0.4     # no category can take more than 40% of the itinerary

BUDGET_FACTOR = {
    "low": {1: 1.0, 2: 0.9, 3: 0.6},
    "medium": {1: 1.0, 2: 1.0, 3: 0.85},
    "high": {1: 1.0, 2: 1.0, 3: 1.0},
}
POPULAR_RATING = 4.6         # "avoid crowds" penalises the most famous places


def _clamp(x):
    return max(0.0, min(1.0, x))


def _keywords_match(phrase, place):
    """True if a free-text phrase ('beach day', 'museums') refers to this place."""
    words = phrase.lower().replace("-", " ").split()
    for w in words:
        if KEYWORDS_TO_CATEGORY.get(w) == place["category"]:
            return True
    text = f"{place.get('name', '')} {place.get('description') or ''}".lower()
    return any(len(w) >= 4 and w in text for w in words)


def member_place_score(place, prefs):
    interests = prefs.get("interests", {})
    score = interests.get(place["category"], 5) / 10

    swipe = next((s["liked"] for s in prefs.get("swipes", []) if s.get("placeId") == place["id"]), None)
    if swipe is True:
        score = 0.6 * score + 0.4
    elif swipe is False:
        score = 0.4 * score

    price = place.get("priceLevel")
    if price in (1, 2, 3):
        score *= BUDGET_FACTOR.get(prefs.get("budget", "medium"), BUDGET_FACTOR["medium"])[price]

    parsed = prefs.get("freeTextParsed") or {}
    if any(_keywords_match(m, place) for m in parsed.get("must", [])):
        score += 0.2
    for avoid in parsed.get("avoid", []):
        if "crowd" in avoid.lower() and (place.get("rating") or 0) >= POPULAR_RATING:
            score -= 0.3
        elif _keywords_match(avoid, place):
            score -= 0.3
    return round(_clamp(score), 3)


def _explicit_swipe(prefs, place_id):
    return next((s["liked"] for s in prefs.get("swipes", []) if s.get("placeId") == place_id), None)


def score(places, preferences, max_places=None):
    if not preferences:
        raise ValueError("score() needs at least one traveller")
    members = [p["memberId"] for p in preferences]

    per_place = {}
    for place in places:
        per_member = {p["memberId"]: member_place_score(place, p) for p in preferences}
        values = list(per_member.values())
        group = 0.5 * mean(values) + 0.5 * min(values)
        per_place[place["id"]] = {"placeId": place["id"], "groupScore": round(group, 3), "perMember": per_member}

    ranked = sorted(per_place.values(), key=lambda r: r["groupScore"], reverse=True)

    k = len(places) if max_places is None else max(0, min(max_places, len(places)))
    selected = _fair_selection(places, per_place, members, k)

    conflicts = []
    selected_set = set(selected)
    for place in places:
        pm = per_place[place["id"]]["perMember"]
        loved = [m["memberId"] for m in preferences
                 if pm[m["memberId"]] >= LOVE_THRESHOLD or _explicit_swipe(m, place["id"]) is True]
        disliked = [m["memberId"] for m in preferences
                    if pm[m["memberId"]] <= DISLIKE_THRESHOLD or _explicit_swipe(m, place["id"]) is False]
        loved = [m for m in loved if m not in disliked]
        if loved and disliked:
            conflicts.append({
                "placeId": place["id"],
                "lovedBy": loved,
                "dislikedBy": disliked,
                "decision": "included" if place["id"] in selected_set else "excluded",
            })

    satisfaction = {
        m: round(mean(per_place[pid]["perMember"][m] for pid in selected), 3) if selected else 0.0
        for m in members
    }
    return {
        "rankedPlaces": ranked,
        "conflicts": conflicts,
        "selectedPlaceIds": selected,
        "memberSatisfaction": satisfaction,
    }


def _fair_selection(places, per_place, members, k):
    by_id = {p["id"]: p for p in places}
    remaining = list(by_id)
    totals = {m: 0.0 for m in members}
    category_count = {}
    category_cap = max(2, math.ceil(k * MAX_CATEGORY_SHARE))
    selected = []

    while len(selected) < k and remaining:
        worst = min(members, key=lambda m: totals[m]) if selected else None

        def step_value(pid):
            group = per_place[pid]["groupScore"]
            if worst is None:
                return group
            return GROUP_WEIGHT * group + FAIRNESS_WEIGHT * per_place[pid]["perMember"][worst]

        candidates = [pid for pid in remaining if category_count.get(by_id[pid]["category"], 0) < category_cap]
        if not candidates:          # every category is full: relax the cap
            candidates = remaining
        best = max(candidates, key=lambda pid: (step_value(pid), per_place[pid]["groupScore"], pid))

        selected.append(best)
        remaining.remove(best)
        cat = by_id[best]["category"]
        category_count[cat] = category_count.get(cat, 0) + 1
        for m in members:
            totals[m] += per_place[best]["perMember"][m]
    return selected
