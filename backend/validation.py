"""Input validation against the team contracts. Never trust the client."""

import re
from datetime import date

from places.categories import BUDGETS, CATEGORIES, PACES

MAX_TRIP_DAYS = 7
MIN_GROUP_SIZE, MAX_GROUP_SIZE = 2, 10   # travellers per trip, creator included
NAME_RE = re.compile(r"^[\w .'-]{1,40}$", re.UNICODE)
DESTINATION_RE = re.compile(r"^[^\W\d_][\w .'-]{1,59}$", re.UNICODE)


class ValidationError(Exception):
    pass


def require_str(body, field, pattern, label):
    value = body.get(field)
    if not isinstance(value, str) or not pattern.match(value.strip()):
        raise ValidationError(f"'{field}' must be a valid {label}")
    return " ".join(value.split())


def parse_date(value, field):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError(f"'{field}' must be a date in YYYY-MM-DD format") from None


def validate_new_trip(body):
    destination = require_str(body, "destination", DESTINATION_RE, "city name")
    creator = require_str(body, "creatorName", NAME_RE, "name (max 40 characters)")
    start = parse_date(body.get("startDate"), "startDate")
    end = parse_date(body.get("endDate"), "endDate")
    if end < start:
        raise ValidationError("'endDate' must be on or after 'startDate'")
    if (end - start).days + 1 > MAX_TRIP_DAYS:
        raise ValidationError(f"Trips are limited to {MAX_TRIP_DAYS} days in the MVP")
    group_size = body.get("groupSize")
    if isinstance(group_size, bool) or not isinstance(group_size, int) \
            or not MIN_GROUP_SIZE <= group_size <= MAX_GROUP_SIZE:
        raise ValidationError(f"'groupSize' must be a whole number of travellers from {MIN_GROUP_SIZE} to {MAX_GROUP_SIZE}")
    return destination, creator, start.isoformat(), end.isoformat(), group_size


def validate_join(body):
    name = require_str(body, "name", NAME_RE, "name (max 40 characters)")
    token = body.get("token")
    if not isinstance(token, str) or not token:
        raise ValidationError("'token' from the invite link is required")
    return name, token


def validate_preferences(body):
    """Contract 3.1. Returns a clean dict (without memberId/name, the server adds them)."""
    interests = body.get("interests")
    if not isinstance(interests, dict):
        raise ValidationError("'interests' must be an object with the 8 categories")
    missing = [c for c in CATEGORIES if c not in interests]
    unknown = [c for c in interests if c not in CATEGORIES]
    if missing or unknown:
        raise ValidationError(f"'interests' must contain exactly the 8 categories (missing {missing}, unknown {unknown})")
    clean_interests = {}
    for c in CATEGORIES:
        v = interests[c]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 10:
            raise ValidationError(f"interest '{c}' must be a number from 0 to 10")
        clean_interests[c] = round(float(v), 1)

    pace, budget = body.get("pace"), body.get("budget")
    if pace not in PACES:
        raise ValidationError(f"'pace' must be one of {PACES}")
    if budget not in BUDGETS:
        raise ValidationError(f"'budget' must be one of {BUDGETS}")

    swipes = body.get("swipes", [])
    if not isinstance(swipes, list) or len(swipes) > 100:
        raise ValidationError("'swipes' must be a list (max 100)")
    clean_swipes = []
    for s in swipes:
        if not isinstance(s, dict) or not isinstance(s.get("placeId"), str) or not isinstance(s.get("liked"), bool):
            raise ValidationError("each swipe must be {placeId: string, liked: boolean}")
        clean_swipes.append({"placeId": s["placeId"][:80], "liked": s["liked"]})

    free_text = body.get("freeText", "")
    if not isinstance(free_text, str) or len(free_text) > 500:
        raise ValidationError("'freeText' must be text of at most 500 characters")

    return {"interests": clean_interests, "pace": pace, "budget": budget,
            "swipes": clean_swipes, "freeText": free_text.strip()}
