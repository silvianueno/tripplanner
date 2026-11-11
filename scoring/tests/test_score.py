"""Scoring tests with deliberately conflicting travellers (Martina's first deliverable)."""

from places.categories import CATEGORIES
from scoring.score import member_place_score, score


def prefs(member_id, name, budget="medium", swipes=None, must=None, avoid=None, **interests):
    base = {c: 5 for c in CATEGORIES}
    base.update(interests)
    return {"memberId": member_id, "name": name, "interests": base, "pace": "moderate", "budget": budget,
            "swipes": swipes or [], "freeTextParsed": {"must": must or [], "avoid": avoid or []}}


PLACES = [
    {"id": "museum", "name": "Art Museum", "category": "culture_museums", "lat": 0, "lon": 0, "rating": 4.5, "priceLevel": 2},
    {"id": "club", "name": "Night Club", "category": "nightlife", "lat": 0, "lon": 0, "rating": 4.1, "priceLevel": 2},
    {"id": "beach", "name": "City Beach", "category": "beaches", "lat": 0, "lon": 0, "rating": 4.3, "priceLevel": 1},
    {"id": "market", "name": "Food Market", "category": "food", "lat": 0, "lon": 0, "rating": 4.4, "priceLevel": 1},
    {"id": "luxury", "name": "Luxury Street", "category": "shopping", "lat": 0, "lon": 0, "rating": 4.6, "priceLevel": 3},
    {"id": "cathedral", "name": "Old Cathedral", "category": "history_landmarks", "lat": 0, "lon": 0, "rating": 4.8, "priceLevel": 1},
]


def test_contract_shape_and_ranges():
    result = score(PLACES, [prefs("m1", "Anna", food=9), prefs("m2", "Marc", nightlife=9)], max_places=3)
    assert set(result) >= {"rankedPlaces", "conflicts", "selectedPlaceIds", "memberSatisfaction"}
    for r in result["rankedPlaces"]:
        assert 0 <= r["groupScore"] <= 1
        assert set(r["perMember"]) == {"m1", "m2"}
        assert all(0 <= v <= 1 for v in r["perMember"].values())
    scores = [r["groupScore"] for r in result["rankedPlaces"]]
    assert scores == sorted(scores, reverse=True)
    assert len(result["selectedPlaceIds"]) == 3


def test_interest_scale_is_divided_by_10():
    p = prefs("m1", "Anna", food=10)
    assert member_place_score(PLACES[3], p) == 1.0
    p = prefs("m1", "Anna", food=0)
    assert member_place_score(PLACES[3], p) == 0.0


def test_swipes_move_the_score():
    neutral = member_place_score(PLACES[0], prefs("m1", "A"))
    liked = member_place_score(PLACES[0], prefs("m1", "A", swipes=[{"placeId": "museum", "liked": True}]))
    disliked = member_place_score(PLACES[0], prefs("m1", "A", swipes=[{"placeId": "museum", "liked": False}]))
    assert disliked < neutral < liked


def test_low_budget_penalises_expensive_places():
    rich = member_place_score(PLACES[4], prefs("m1", "A", budget="high", shopping=8))
    poor = member_place_score(PLACES[4], prefs("m1", "A", budget="low", shopping=8))
    assert poor < rich


def test_free_text_must_and_avoid():
    base = member_place_score(PLACES[2], prefs("m1", "A"))
    assert member_place_score(PLACES[2], prefs("m1", "A", must=["beach day"])) > base
    assert member_place_score(PLACES[0], prefs("m1", "A", avoid=["museums"])) < member_place_score(PLACES[0], prefs("m1", "A"))
    assert member_place_score(PLACES[5], prefs("m1", "A", avoid=["crowds"])) < member_place_score(PLACES[5], prefs("m1", "A"))


def test_conflict_detected_with_decision():
    anna = prefs("m1", "Anna", culture_museums=10, nightlife=0)
    marc = prefs("m2", "Marc", culture_museums=0, nightlife=10)
    result = score(PLACES, [anna, marc], max_places=3)
    by_place = {c["placeId"]: c for c in result["conflicts"]}
    assert by_place["museum"]["lovedBy"] == ["m1"] and by_place["museum"]["dislikedBy"] == ["m2"]
    assert by_place["club"]["lovedBy"] == ["m2"] and by_place["club"]["dislikedBy"] == ["m1"]
    for c in result["conflicts"]:
        assert c["decision"] in ("included", "excluded")
        assert (c["decision"] == "included") == (c["placeId"] in result["selectedPlaceIds"])


def test_fairness_minority_traveller_is_not_ignored():
    """Three food lovers and one beach lover: the beach lover must still get a beach."""
    group = [prefs(f"m{i}", f"Foodie{i}", food=10, beaches=1) for i in range(3)]
    group.append(prefs("m9", "Beachy", food=2, beaches=10))
    places = [{"id": f"food{i}", "name": f"Restaurant {i}", "category": "food", "lat": 0, "lon": 0,
               "rating": 4.5, "priceLevel": 1} for i in range(6)]
    places.append({"id": "beach", "name": "Beach", "category": "beaches", "lat": 0, "lon": 0, "rating": 4.0, "priceLevel": 1})
    result = score(places, group, max_places=4)
    assert "beach" in result["selectedPlaceIds"]


def test_category_cap_gives_variety():
    group = [prefs("m1", "A", food=10), prefs("m2", "B", food=10)]
    others = [p for p in PLACES if p["category"] != "food"]
    places = [{"id": f"f{i}", "name": f"Food {i}", "category": "food", "lat": 0, "lon": 0, "rating": 4.5,
               "priceLevel": 1} for i in range(10)] + others
    result = score(places, group, max_places=5)
    food = [pid for pid in result["selectedPlaceIds"] if pid.startswith("f")]
    assert len(food) == 2  # 40% of 5 rounded up, even though everyone loves food


def test_cap_is_relaxed_when_there_is_nothing_else():
    group = [prefs("m1", "A", food=10), prefs("m2", "B", food=10)]
    places = [{"id": f"f{i}", "name": f"Food {i}", "category": "food", "lat": 0, "lon": 0, "rating": 4.5,
               "priceLevel": 1} for i in range(4)]
    assert len(score(places, group, max_places=4)["selectedPlaceIds"]) == 4


def test_needs_travellers():
    import pytest
    with pytest.raises(ValueError):
        score(PLACES, [])
