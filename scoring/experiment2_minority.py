
from scoring import score as scoring
from scoring.tests.test_score import PLACES, prefs

# Three travellers with conflicting preferences

# Experiment 2: Three travellers vs one minority traveller
travellers = [
    prefs("m1", "Anna",
          beaches=10, nightlife=9, food=9,
          culture_museums=0, history_landmarks=0, shopping=5),

    prefs("m2", "Marc",
          beaches=9, nightlife=10, food=8,
          culture_museums=1, history_landmarks=0, shopping=5),

    prefs("m3", "Silvia",
          beaches=10, nightlife=8, food=9,
          culture_museums=0, history_landmarks=1, shopping=5),

    prefs("m4", "Martina",
          beaches=0, nightlife=0, food=1,
          culture_museums=10, history_landmarks=10, shopping=5),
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
