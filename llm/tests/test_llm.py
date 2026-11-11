"""LLM module tests: validation, fallbacks and the anti-hallucination guard."""

import pytest

from llm import bedrock, free_text, itinerary


def test_rule_based_free_text():
    parsed = free_text.rule_based("I love beaches and tapas, but I hate museums and crowds")
    assert parsed["must"] == ["beaches", "tapas"]
    assert parsed["avoid"] == ["museums", "crowds"]


def test_validate_forces_contract_shape():
    out = free_text.validate({"must": ["Beach Day!!", 3, "a very long phrase with many words"], "avoid": "x"})
    assert out == {"avoid": [], "must": ["beach day", "a very long phrase"]}


def test_parse_free_text_uses_llm_when_available(monkeypatch):
    monkeypatch.setattr(bedrock, "converse_json", lambda *a, **k: ({"must": ["Sunset views"], "avoid": []}, {"mode": "bedrock"}))
    assert free_text.parse_free_text("I want sunset views") == {"avoid": [], "must": ["sunset views"]}


def test_parse_free_text_falls_back_without_llm(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    assert free_text.parse_free_text("no nightlife please")["avoid"] == ["nightlife"]
    assert free_text.parse_free_text("") == {"avoid": [], "must": []}


def test_extract_json_is_tolerant():
    assert bedrock.extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert bedrock.extract_json("no json here") is None


PLACES = {
    "p1": {"id": "p1", "name": "Sagrada Família", "category": "history_landmarks", "lat": 41.40, "lon": 2.17, "description": "Basilica."},
    "p2": {"id": "p2", "name": "Barceloneta Beach", "category": "beaches", "lat": 41.37, "lon": 2.19, "description": None},
}
SCHEDULE = [{"day": 1, "items": [{"placeId": "p1", "time": "morning"}, {"placeId": "p2", "time": "afternoon"}], "distanceKm": 3.2}]
SCORING = {
    "rankedPlaces": [{"placeId": "p1", "groupScore": 0.8, "perMember": {"m1": 0.9, "m2": 0.7}},
                     {"placeId": "p2", "groupScore": 0.5, "perMember": {"m1": 0.2, "m2": 0.9}}],
    "conflicts": [{"placeId": "p2", "lovedBy": ["m2"], "dislikedBy": ["m1"], "decision": "included"}],
    "selectedPlaceIds": ["p1", "p2"],
    "memberSatisfaction": {"m1": 0.55, "m2": 0.8},
}
PREFS = [{"memberId": "m1", "name": "Anna", "interests": {"beaches": 9}, "pace": "relaxed", "budget": "low"},
         {"memberId": "m2", "name": "Marc", "interests": {"beaches": 2}, "pace": "moderate", "budget": "medium"}]


def test_itinerary_fallback_follows_contract(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    it, meta = itinerary.write_itinerary("Barcelona", SCHEDULE, PLACES, SCORING, PREFS)
    assert meta["mode"] == "mock"
    assert [i["placeId"] for i in it["days"][0]["items"]] == ["p1", "p2"]
    assert all(i["description"] for i in it["days"][0]["items"])
    assert it["groupScore"] == 0.65
    assert any("Barceloneta Beach" in t for t in it["tradeoffs"])
    assert any("Anna" in t for t in it["tradeoffs"])


def test_itinerary_llm_cannot_add_places(monkeypatch):
    answer = {"descriptions": {"p1": "Great for Anna.", "p999": "An invented place!"},
              "tradeoffs": ["Marc gave up a museum."], "summary": "Sunny trip."}
    monkeypatch.setattr(bedrock, "converse_json", lambda *a, **k: (answer, {"mode": "bedrock", "model": "x"}))
    it, meta = itinerary.write_itinerary("Barcelona", SCHEDULE, PLACES, SCORING, PREFS)
    ids = [i["placeId"] for d in it["days"] for i in d["items"]]
    assert ids == ["p1", "p2"]                       # structure comes from the scheduler, never the LLM
    assert meta["hallucinatedPlaceIds"] == ["p999"]  # logged, and discarded
    assert it["days"][0]["items"][0]["description"] == "Great for Anna."
    assert it["days"][0]["items"][1]["description"]  # missing text filled by the fallback
    assert it["tradeoffs"] == ["Marc gave up a museum."] and it["summary"] == "Sunny trip."


@pytest.mark.parametrize("bad", [None, {"descriptions": "oops", "tradeoffs": "nope"}, {"tradeoffs": [1, ""]}])
def test_itinerary_survives_bad_llm_output(monkeypatch, bad):
    monkeypatch.setattr(bedrock, "converse_json", lambda *a, **k: (bad, {"mode": "fallback"}))
    it, _ = itinerary.write_itinerary("Barcelona", SCHEDULE, PLACES, SCORING, PREFS)
    assert it["tradeoffs"] and all(isinstance(t, str) and t for t in it["tradeoffs"])
    assert all(i["description"] for d in it["days"] for i in d["items"])
