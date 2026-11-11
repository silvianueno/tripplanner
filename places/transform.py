"""TRANSFORM step: turn raw API records into clean Place JSON (contract 3.2).

Data wrangling as seen in class (discover -> clean -> normalize -> enrich):
  * clean:      drop unnamed / tiny-name records, drop duplicates
  * normalize:  map OpenTripMap "kinds" onto our 8 fixed categories,
                convert the 1-3 rate into an approximate 0-5 rating
  * enrich:     default visit duration per category, short description
  * balance:    cap places per category so the swipe deck has variety
"""

import re
import unicodedata

from places.categories import CATEGORIES, DEFAULT_DURATION_MIN

MAX_PER_CATEGORY = 8
MAX_PLACES = 48
MIN_NAME_LEN = 3
DESCRIPTION_MAX_CHARS = 280

# Ordered: the first matching kind wins. More specific kinds go first
# (a park is "cultural,urban_environment,gardens_and_parks" -> nature_outdoors).
KIND_TO_CATEGORY = [
    ("beaches", "beaches"),
    ("nightclubs", "nightlife"),
    ("bars", "nightlife"),
    ("pubs", "nightlife"),
    ("alcohol", "nightlife"),
    ("marketplaces", "local_experience"),
    ("museums", "culture_museums"),
    ("art_galleries", "culture_museums"),
    ("theatres_and_entertainments", "culture_museums"),
    ("gardens_and_parks", "nature_outdoors"),
    ("view_points", "nature_outdoors"),
    ("natural", "nature_outdoors"),
    ("restaurants", "food"),
    ("cafes", "food"),
    ("foods", "food"),
    ("malls", "shopping"),
    ("shops", "shopping"),
    ("amusements", "local_experience"),
    ("sport", "local_experience"),
    ("stadiums", "local_experience"),
    ("historic", "history_landmarks"),
    ("architecture", "history_landmarks"),
    ("religion", "history_landmarks"),
    ("monuments_and_memorials", "history_landmarks"),
    ("cultural", "culture_museums"),
    ("urban_environment", "local_experience"),
    ("interesting_places", "history_landmarks"),
]

RATE_TO_RATING = {1: 3.8, 2: 4.2, 3: 4.6}


def map_kinds_to_category(kinds):
    kind_set = {k.strip() for k in (kinds or "").split(",") if k.strip()}
    for kind, category in KIND_TO_CATEGORY:
        if kind in kind_set:
            return category
    return None


def approx_rating(rate):
    """OpenTripMap popularity (1..3, h = heritage) -> approximate 0-5 rating."""
    if rate is None:
        return None
    text = str(rate)
    heritage = text.endswith("h")
    try:
        value = int(text.rstrip("h"))
    except ValueError:
        return None
    if value > 3:
        value, heritage = value - 4, True
    base = RATE_TO_RATING.get(value)
    if base is None:
        return None
    return round(min(5.0, base + (0.2 if heritage else 0.0)), 1)


def normalize_name(name):
    """Lowercase, no accents, no punctuation: used to detect duplicates."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def short_description(text):
    if not text:
        return None
    text = " ".join(text.split())
    if len(text) <= DESCRIPTION_MAX_CHARS:
        return text
    cut = text[:DESCRIPTION_MAX_CHARS]
    last_stop = cut.rfind(". ")
    return (cut[: last_stop + 1] if last_stop > 80 else cut.rstrip() + "...")


def transform_opentripmap(raw):
    """raw = output of opentripmap.fetch_city -> list of Place dicts."""
    details = raw.get("details", {})
    places = []
    for feat in raw.get("features", []):
        name = (feat.get("name") or "").strip()
        point = feat.get("point") or {}
        category = map_kinds_to_category(feat.get("kinds"))
        if len(name) < MIN_NAME_LEN or category is None or "lat" not in point:
            continue
        detail = details.get(feat.get("xid"), {})
        text = (detail.get("wikipedia_extracts") or {}).get("text") or (detail.get("info") or {}).get("descr")
        places.append({
            "id": feat["xid"],
            "name": name,
            "category": category,
            "lat": round(float(point["lat"]), 5),
            "lon": round(float(point["lon"]), 5),
            "rating": approx_rating(feat.get("rate")),
            "priceLevel": None,  # OpenTripMap has no price data (allowed by the contract)
            "durationMin": DEFAULT_DURATION_MIN[category],
            "description": short_description(text),
        })
    return clean_and_balance(places)


def clean_and_balance(places):
    """Validate, dedupe and keep a balanced set. Works for API and seed data."""
    seen_names = set()
    by_category = {c: [] for c in CATEGORIES}
    for p in places:
        if p.get("category") not in by_category:
            continue
        key = normalize_name(p.get("name"))
        if len(key) < MIN_NAME_LEN or key in seen_names:
            continue
        if not _valid_coords(p.get("lat"), p.get("lon")):
            continue
        seen_names.add(key)
        by_category[p["category"]].append(p)

    result = []
    for category in CATEGORIES:
        ranked = sorted(by_category[category], key=lambda p: p.get("rating") or 0, reverse=True)
        result.extend(ranked[:MAX_PER_CATEGORY])
    result.sort(key=lambda p: p.get("rating") or 0, reverse=True)
    return result[:MAX_PLACES]


def merge(primary, fallback):
    """Fill thin API results with seed places (no duplicates by name)."""
    names = {normalize_name(p["name"]) for p in primary}
    extra = [p for p in fallback if normalize_name(p["name"]) not in names]
    return clean_and_balance(primary + extra)


def _valid_coords(lat, lon):
    try:
        return -90 <= float(lat) <= 90 and -180 <= float(lon) <= 180
    except (TypeError, ValueError):
        return False
