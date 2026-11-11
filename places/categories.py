"""Fixed values from the team contract (section 2). Single source of truth.

Every module (backend validation, scoring, frontend labels) uses these exact
strings. If something changes here it must go through the group chat first.
"""

CATEGORIES = [
    "food",
    "culture_museums",
    "history_landmarks",
    "nightlife",
    "nature_outdoors",
    "beaches",
    "shopping",
    "local_experience",
]

PACES = ["relaxed", "moderate", "intense"]
BUDGETS = ["low", "medium", "high"]
TIMES = ["morning", "afternoon", "evening"]
TRIP_STATUSES = ["collecting", "generating", "done", "failed"]
DEMO_CITIES = ["Barcelona", "Rome", "London"]

# How many activities fit in one day for each pace.
PLACES_PER_DAY = {"relaxed": 3, "moderate": 4, "intense": 5}

# Typical visit length when the data source does not give one.
DEFAULT_DURATION_MIN = {
    "food": 60,
    "culture_museums": 120,
    "history_landmarks": 75,
    "nightlife": 120,
    "nature_outdoors": 90,
    "beaches": 150,
    "shopping": 90,
    "local_experience": 90,
}

# Words people use in free text, mapped to our categories. Used by scoring
# (must/avoid matching) and by the rule-based free-text fallback.
KEYWORDS_TO_CATEGORY = {
    "food": "food", "eat": "food", "eating": "food", "tapas": "food",
    "restaurant": "food", "restaurants": "food", "market": "food",
    "pasta": "food", "pizza": "food", "gelato": "food", "foodie": "food",
    "museum": "culture_museums", "museums": "culture_museums",
    "art": "culture_museums", "gallery": "culture_museums",
    "galleries": "culture_museums", "culture": "culture_museums",
    "history": "history_landmarks", "historic": "history_landmarks",
    "monument": "history_landmarks", "monuments": "history_landmarks",
    "landmark": "history_landmarks", "landmarks": "history_landmarks",
    "church": "history_landmarks", "architecture": "history_landmarks",
    "nightlife": "nightlife", "party": "nightlife", "parties": "nightlife",
    "bar": "nightlife", "bars": "nightlife", "club": "nightlife",
    "clubs": "nightlife", "drinks": "nightlife", "cocktails": "nightlife",
    "nature": "nature_outdoors", "park": "nature_outdoors",
    "parks": "nature_outdoors", "hike": "nature_outdoors",
    "hiking": "nature_outdoors", "views": "nature_outdoors",
    "viewpoint": "nature_outdoors", "garden": "nature_outdoors",
    "gardens": "nature_outdoors", "outdoors": "nature_outdoors",
    "beach": "beaches", "beaches": "beaches", "sea": "beaches",
    "swim": "beaches", "swimming": "beaches",
    "shopping": "shopping", "shops": "shopping", "shop": "shopping",
    "boutiques": "shopping",
    "local": "local_experience", "locals": "local_experience",
    "authentic": "local_experience", "football": "local_experience",
    "stadium": "local_experience", "show": "local_experience",
    "flamenco": "local_experience",
}


def is_valid_category(value):
    return value in CATEGORIES
