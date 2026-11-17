
from scoring import score as scoring
from scoring.tests.test_score import PLACES, prefs

# Three travellers with conflicting preferences

# Experiment 2: Three travellers vs one minority traveller

# Experiment 3: Budget and must/avoid preferences
travellers = [
    prefs("m1", "Anna",
          budget="low",
          must=["museum"],
          avoid=["luxury"],
          culture_museums=10,
          history_landmarks=9,
          beaches=2,
          food=5,
          shopping=1),

    prefs("m2", "Marc",
          budget="high",
          must=["beach"],
          avoid=["museum"],
          culture_museums=1,
          history_landmarks=2,
          beaches=10,
          food=8,
          shopping=9),

    prefs("m3", "Martina",
          budget="medium",
          must=["market"],
          avoid=["luxury"],
          culture_museums=6,
          history_landmarks=5,
          beaches=7,
          food=10,
          shopping=3),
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

print("\n=== BUDGET VALIDATION ===")

from scoring.score import member_place_score

luxury = next(p for p in PLACES if p["id"] == "luxury")

for budget in ["low", "medium", "high"]:
    traveller = prefs("test", "Test", budget=budget, shopping=10)
    result = member_place_score(luxury, traveller)
    print(f"Budget {budget}: {result:.1%}")

print("\n=== MUST / AVOID VALIDATION ===")

museum = next(p for p in PLACES if p["id"] == "museum")

normal = prefs("test", "Test", culture_museums=5)
with_must = prefs("test", "Test", culture_museums=5, must=["museum"])
with_avoid = prefs("test", "Test", culture_museums=5, avoid=["museum"])

print("Museum - normal:", member_place_score(museum, normal))
print("Museum - must:", member_place_score(museum, with_must))
print("Museum - avoid:", member_place_score(museum, with_avoid))


