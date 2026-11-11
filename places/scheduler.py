"""Schedule the selected places into days, grouping them by proximity.

Simple, explainable greedy algorithm (no exact route optimisation, which is
out of scope in the proposal):

  1. Each day starts with the most important place still unassigned
     (the selection order from scoring = priority).
  2. Keep adding the unassigned place closest to any place already in that day
     until the day is full (places per day depends on the group pace).
  3. Inside a day, order the visits as a nearest-neighbour walk and split them
     into morning / afternoon / evening. Nightlife always goes to the evening.
"""

import math

TIME_SLOTS = ["morning", "afternoon", "evening"]
EVENING_CATEGORIES = {"nightlife"}
MAX_SAME_CATEGORY_PER_DAY = 2
MORNING_FRIENDLY = {"culture_museums", "history_landmarks"}
SLOT_PREFERENCES = {
    "culture_museums": ["morning", "afternoon"],
    "history_landmarks": ["morning", "afternoon"],
    "beaches": ["afternoon", "morning"],
    "nature_outdoors": ["morning", "afternoon", "evening"],
    "shopping": ["afternoon", "morning"],
    "food": ["afternoon", "evening", "morning"],
    "local_experience": ["afternoon", "evening", "morning"],
    "nightlife": ["evening"],
}


def haversine_km(a, b):
    """Great-circle distance between two places in km."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _group_into_days(places, days, per_day):
    pending = list(places)
    groups = []
    for _ in range(days):
        if not pending:
            break
        day = [pending.pop(0)]
        while len(day) < per_day and pending:
            # Variety inside a day: at most 2 places of the same category if there is an alternative.
            varied = [p for p in pending if sum(q["category"] == p["category"] for q in day) < MAX_SAME_CATEGORY_PER_DAY]
            nearest = min(varied or pending, key=lambda p: min(haversine_km(p, q) for q in day))
            pending.remove(nearest)
            day.append(nearest)
        groups.append(day)
    # Leftovers (only if per_day * days < len(places)) go to the closest day.
    for p in pending:
        closest = min(groups, key=lambda g: min(haversine_km(p, q) for q in g))
        closest.append(p)
    return groups


def _walk_order(day):
    """Nearest-neighbour route, starting from a museum/landmark if there is one."""
    start = next((p for p in day if p["category"] in MORNING_FRIENDLY), day[0])
    route, pending = [start], [p for p in day if p is not start]
    while pending:
        nxt = min(pending, key=lambda p: haversine_km(route[-1], p))
        pending.remove(nxt)
        route.append(nxt)
    return route


def _assign_slots(route):
    """Give each visit a sensible time of day, keeping the walking order when possible.

    Every category has preferred slots (beach in the afternoon, bars in the
    evening...). Each slot holds at most ceil(n/3) visits so the day is spread out.
    The most constrained visits choose first.
    """
    n = len(route)
    capacity = {s: math.ceil(n / 3) for s in TIME_SLOTS}
    chosen = {}
    order = sorted(range(n), key=lambda i: (len(SLOT_PREFERENCES.get(route[i]["category"], TIME_SLOTS)), i))
    for i in order:
        category = route[i]["category"]
        if category in EVENING_CATEGORIES:
            chosen[i] = "evening"           # nightlife is always in the evening
            capacity["evening"] -= 1
            continue
        prefs = SLOT_PREFERENCES.get(category, TIME_SLOTS)
        slot = next((s for s in prefs if capacity[s] > 0), None)
        if slot is None:                    # preferred slots full: closest free slot by walking order
            slot = next((s for s in TIME_SLOTS[min(2, i * 3 // n):] + TIME_SLOTS if capacity[s] > 0), prefs[0])
        chosen[i] = slot
        capacity[slot] -= 1
    ordered = sorted(range(n), key=lambda i: (TIME_SLOTS.index(chosen[i]), i))
    return [{"placeId": route[i]["id"], "time": chosen[i]} for i in ordered]


def schedule(places_by_id, selected_ids, days, per_day):
    """Return [{"day": 1, "items": [{"placeId", "time"}], "distanceKm": x}, ...]."""
    selected = [places_by_id[i] for i in selected_ids if i in places_by_id]
    if not selected or days < 1:
        return []
    result = []
    for number, group in enumerate(_group_into_days(selected, days, per_day), start=1):
        route = _walk_order(group)
        distance = sum(haversine_km(a, b) for a, b in zip(route, route[1:]))
        result.append({"day": number, "items": _assign_slots(route), "distanceKm": round(distance, 1)})
    return result
