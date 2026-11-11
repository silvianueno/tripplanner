"""write_itinerary: turn the fixed schedule into the final itinerary (contract 3.4).

Anti-hallucination design (challenge #1 of the proposal):
  * The LLM never chooses places. Scoring + scheduler decide WHAT and WHEN.
  * The LLM only writes text (descriptions, trade-offs, summary) about the
    placeIds it is given (grounding).
  * The answer is validated: unknown placeIds are discarded, missing texts are
    filled by the rule-based writer, lengths are capped.
"""

import json
from statistics import mean

from llm import bedrock, prompts

CATEGORY_LABEL = {
    "food": "food",
    "culture_museums": "museums and culture",
    "history_landmarks": "history and landmarks",
    "nightlife": "nightlife",
    "nature_outdoors": "nature and the outdoors",
    "beaches": "beaches",
    "shopping": "shopping",
    "local_experience": "local experiences",
}
MAX_TEXT = 300
MAX_TRADEOFFS = 4


def _names(ids, names_by_id):
    names = [names_by_id.get(i, i) for i in ids]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _top_interests(prefs, n=3):
    ranked = sorted(prefs.get("interests", {}).items(), key=lambda kv: kv[1], reverse=True)
    return [CATEGORY_LABEL.get(c, c) for c, v in ranked[:n] if v >= 6]


# ----------------------------------------------------------- rule-based writer

def fallback_description(place, per_member, names_by_id):
    fans = [m for m, s in per_member.items() if s >= 0.7]
    base = place.get("description") or f"A {CATEGORY_LABEL.get(place['category'], place['category'])} stop."
    if fans and len(fans) < len(per_member):
        hook = f"A pick for {_names(fans, names_by_id)}."
    elif fans:
        hook = "Everyone in the group should enjoy this one."
    else:
        hook = "A balanced choice for the whole group."
    return f"{base} {hook}"[:MAX_TEXT]


def fallback_tradeoffs(scoring, places_by_id, all_places, preferences, names_by_id):
    out = []
    ranked = {r["placeId"]: r for r in scoring["rankedPlaces"]}

    def disagreement(c):
        values = ranked.get(c["placeId"], {}).get("perMember", {}).values()
        return (max(values) - min(values)) if values else 0

    # Explain the strongest disagreement that was included and the strongest that was left out.
    picked = []
    for decision in ("included", "excluded"):
        same = [c for c in scoring["conflicts"] if c["decision"] == decision]
        if same:
            picked.append(max(same, key=disagreement))
    for c in picked:
        place = places_by_id.get(c["placeId"]) or {"name": c["placeId"]}
        g = ranked.get(c["placeId"], {}).get("groupScore", 0)
        if c["decision"] == "included":
            verb = "was" if len(c["dislikedBy"]) == 1 else "were"
            out.append(f"{place['name']} is in although {_names(c['dislikedBy'], names_by_id)} "
                       f"{verb} not keen: {_names(c['lovedBy'], names_by_id)} loved it and it scored "
                       f"{g:.2f} for the group.")
        else:
            out.append(f"{place['name']} was left out: {_names(c['lovedBy'], names_by_id)} wanted it, "
                       f"but {_names(c['dislikedBy'], names_by_id)} disliked it (group score {g:.2f}).")

    satisfaction = scoring.get("memberSatisfaction", {})
    if len(satisfaction) > 1 and max(satisfaction.values()) - min(satisfaction.values()) < 0.1:
        out.append(f"Everyone is similarly matched (around {mean(satisfaction.values()):.0%}), "
                   f"so nobody had to give up much more than the others.")
    elif len(satisfaction) > 1:
        worst = min(satisfaction, key=satisfaction.get)
        best_pick = max(scoring["selectedPlaceIds"], default=None,
                        key=lambda pid: ranked[pid]["perMember"][worst])
        if best_pick:
            out.append(f"{names_by_id.get(worst, worst)} is the least matched traveller "
                       f"({satisfaction[worst]:.0%}), so the planner gave them priority in some picks, "
                       f"such as {places_by_id[best_pick]['name']}.")

    available = {p["category"] for p in all_places}
    for prefs in preferences:
        for cat, value in prefs.get("interests", {}).items():
            if value >= 8 and cat not in available:
                out.append(f"No {CATEGORY_LABEL.get(cat, cat)} options were found for this destination, "
                           f"so {prefs.get('name', prefs['memberId'])}'s wish could not be covered.")
                break
    if not out:
        out.append("Preferences were well aligned, so no major compromises were needed.")
    return out[:MAX_TRADEOFFS]


def fallback_summary(destination, schedule, names_by_id):
    n_items = sum(len(d["items"]) for d in schedule)
    return (f"{len(schedule)} day(s) in {destination} with {n_items} activities, "
            f"balanced for {_names(list(names_by_id), names_by_id)}.")


# ----------------------------------------------------------- LLM writer

def _build_prompt(destination, schedule, places_by_id, scoring, preferences, names_by_id, group_score):
    members = "\n".join(
        f"- {p.get('name', p['memberId'])} ({p['memberId']}): {', '.join(_top_interests(p)) or 'no strong interests'}; "
        f"pace {p.get('pace')}; budget {p.get('budget')}; must {p.get('freeTextParsed', {}).get('must', [])}; "
        f"avoid {p.get('freeTextParsed', {}).get('avoid', [])}"
        for p in preferences
    )
    sched = [{"day": d["day"], "items": [
        {"placeId": i["placeId"], "time": i["time"], "name": places_by_id[i["placeId"]]["name"],
         "category": places_by_id[i["placeId"]]["category"]} for i in d["items"]]} for d in schedule]
    conflicts = [{"place": places_by_id.get(c["placeId"], {}).get("name", c["placeId"]),
                  "lovedBy": [names_by_id.get(m, m) for m in c["lovedBy"]],
                  "dislikedBy": [names_by_id.get(m, m) for m in c["dislikedBy"]],
                  "decision": c["decision"]} for c in scoring["conflicts"][:8]]
    satisfaction = {names_by_id.get(m, m): v for m, v in scoring.get("memberSatisfaction", {}).items()}
    return prompts.ITINERARY_USER.format(
        destination=destination, members=members,
        schedule=json.dumps(sched, ensure_ascii=False),
        conflicts=json.dumps(conflicts, ensure_ascii=False) if conflicts else "none",
        satisfaction=json.dumps(satisfaction), group_score=group_score,
    )


def _valid_text(value):
    return isinstance(value, str) and value.strip() != ""


def write_itinerary(destination, schedule, places_by_id, scoring, preferences, all_places=None):
    """Return (itinerary, meta). itinerary follows contract 3.4 (+ summary, memberSatisfaction)."""
    names_by_id = {p["memberId"]: p.get("name", p["memberId"]) for p in preferences}
    ranked = {r["placeId"]: r for r in scoring["rankedPlaces"]}
    scheduled_ids = [i["placeId"] for d in schedule for i in d["items"]]
    group_score = round(mean(ranked[i]["groupScore"] for i in scheduled_ids), 2) if scheduled_ids else 0.0

    parsed, info = bedrock.converse_json(
        prompts.ITINERARY_SYSTEM,
        _build_prompt(destination, schedule, places_by_id, scoring, preferences, names_by_id, group_score),
        max_tokens=1800, temperature=0.4,
    )
    parsed = parsed if isinstance(parsed, dict) else {}

    llm_desc = parsed.get("descriptions") if isinstance(parsed.get("descriptions"), dict) else {}
    hallucinated = [pid for pid in llm_desc if pid not in set(scheduled_ids)]

    days = []
    for d in schedule:
        items = []
        for item in d["items"]:
            pid = item["placeId"]
            text = llm_desc.get(pid)
            if not _valid_text(text):
                text = fallback_description(places_by_id[pid], ranked[pid]["perMember"], names_by_id)
            items.append({"placeId": pid, "time": item["time"], "description": text.strip()[:MAX_TEXT]})
        days.append({"day": d["day"], "items": items, "distanceKm": d.get("distanceKm")})

    tradeoffs = [t.strip()[:MAX_TEXT] for t in parsed.get("tradeoffs", []) if _valid_text(t)] \
        if isinstance(parsed.get("tradeoffs"), list) else []
    if not tradeoffs:
        tradeoffs = fallback_tradeoffs(scoring, places_by_id, all_places or list(places_by_id.values()),
                                       preferences, names_by_id)
    summary = parsed.get("summary")
    if not _valid_text(summary):
        summary = fallback_summary(destination, schedule, names_by_id)

    itinerary = {
        "days": days,
        "tradeoffs": tradeoffs[:MAX_TRADEOFFS],
        "groupScore": group_score,
        "summary": summary.strip()[:MAX_TEXT],
        "memberSatisfaction": scoring.get("memberSatisfaction", {}),
    }
    meta = {**info, "hallucinatedPlaceIds": hallucinated,
            "llmTexts": sum(1 for pid in scheduled_ids if _valid_text(llm_desc.get(pid)))}
    return itinerary, meta
