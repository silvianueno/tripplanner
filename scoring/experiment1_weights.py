
from scoring import score as scoring
from scoring.tests.test_score import PLACES, prefs

# Three travellers with conflicting preferences

# Experiment 2: Three travellers vs one minority traveller
travellers = [
    prefs(
        "m1", "Anna",
        culture_museums=10,
        history_landmarks=9,
        nightlife=0,
        beaches=1,
        food=3,
        shopping=2
    ),
    prefs(
        "m2", "Marc",
        culture_museums=0,
        history_landmarks=1,
        nightlife=10,
        beaches=8,
        food=9,
        shopping=3
    ),
    prefs(
        "m3", "Martina",
        culture_museums=2,
        history_landmarks=3,
        nightlife=2,
        beaches=10,
        food=6,
        shopping=9
    ),
]


# Compare two different weight configurations
configurations = [
    ("Group priority: 90/10", 0.9, 0.1),
    ("Balanced: 60/40", 0.6, 0.4),
    ("Fairness priority: 20/80", 0.2, 0.8),
]

for name, group_weight, fairness_weight in configurations:
    scoring.GROUP_WEIGHT = group_weight
    scoring.FAIRNESS_WEIGHT = fairness_weight

    result = scoring.score(PLACES, travellers, max_places=3)
    print("\nIndividual scores for selected places:")

    for item in result["rankedPlaces"]:
        if item["placeId"] in result["selectedPlaceIds"]:
            print(item["placeId"], item["perMember"])

    print("\n" + "=" * 55)
    print(name)
    print("=" * 55)

    print("Selected activities:")
    for place_id in result["selectedPlaceIds"]:
        place = next(p for p in PLACES if p["id"] == place_id)
        print(" -", place["name"])

    print("\nMember satisfaction:")
    for member_id, satisfaction in result["memberSatisfaction"].items():
        print(f" {member_id}: {satisfaction:.1%}")

    values = list(result["memberSatisfaction"].values())
    print(f"\nMinimum satisfaction: {min(values):.1%}")
    print(f"Average satisfaction: {sum(values)/len(values):.1%}")
    print(f"Satisfaction gap: {max(values)-min(values):.1%}")
