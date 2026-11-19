"""Lambda tripplanner-generator: the asynchronous generation pipeline.

    load trip + submitted preferences
      -> places from cache (re-run the ETL synchronously if the cache is empty)
      -> scoring.score()            (Martina)  rank + fair selection + conflicts
      -> places.scheduler.schedule  (Silvia)   days by proximity, time slots
      -> llm.write_itinerary        (Adriana)  grounded texts + trade-offs
      -> save new itinerary version, status = done   (or failed + error)
      -> analytics record to S3 (queried with Athena)
      -> trip complete (all groupSize travellers answered)? e-mail the itinerary once (Amazon SNS)
"""

import json
import logging
import os
import time
from datetime import date
from statistics import median

from backend import db, invoke, notify
from llm.itinerary import write_itinerary
from places import storage as places_storage
from places.categories import PLACES_PER_DAY
from places.scheduler import schedule
from scoring.score import score

log = logging.getLogger()
log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def trip_days(trip):
    start, end = date.fromisoformat(trip["startDate"]), date.fromisoformat(trip["endDate"])
    return max(1, (end - start).days + 1)


def group_places_per_day(preferences):
    """Median pace of the group (a compromise between relaxed and intense travellers)."""
    values = sorted(PLACES_PER_DAY.get(p.get("pace"), 4) for p in preferences)
    return int(median(values)) if values else 4


def _load_places(destination):
    places = places_storage.get_places(destination)
    if not places:
        log.info("cache empty for %s, running the ETL synchronously", destination)
        invoke.invoke("PLACES_FUNCTION_NAME", {"destination": destination}, wait=True)
        places = places_storage.get_places(destination)
    return places


def _write_analytics(trip, itinerary, meta, scoring_result, n_members, version):
    """One JSON line per generated itinerary -> s3://datalake/analytics/itineraries/ (Athena table)."""
    satisfaction = scoring_result["memberSatisfaction"]
    record = {
        "trip_id": trip["tripId"], "version": version, "destination": trip["destination"],
        "generated_at": int(time.time()), "days": len(itinerary["days"]), "members": n_members,
        "activities": sum(len(d["items"]) for d in itinerary["days"]),
        "group_score": itinerary["groupScore"],
        "min_member_satisfaction": min(satisfaction.values()) if satisfaction else None,
        "max_member_satisfaction": max(satisfaction.values()) if satisfaction else None,
        "conflicts": len(scoring_result["conflicts"]),
        "conflicts_included": sum(1 for c in scoring_result["conflicts"] if c["decision"] == "included"),
        "llm_mode": meta.get("mode"),
    }
    try:
        places_storage.put_s3(f"analytics/itineraries/{trip['tripId']}-{version}.json", json.dumps(record) + "\n")
    except Exception as exc:  # analytics must never break the user flow
        log.warning("analytics write failed: %s", exc)


def _email_if_complete(trip, itinerary, places_by_id, members):
    """Trip finished = every expected traveller's preferences are IN this itinerary -> e-mail it once."""
    group_size = trip.get("groupSize")
    if not group_size or len(members) < int(group_size) or trip.get("notifiedAt"):
        return
    try:
        subject, body = notify.itinerary_email(trip, itinerary, places_by_id, members)
        message_id = notify.publish_trip_complete(trip["tripId"], [m["memberId"] for m in members], subject, body)
        db.mark_notified(trip["tripId"])
        log.info(json.dumps({"event": "trip_complete_email", "tripId": trip["tripId"],
                             "recipients": len(members), "snsMessageId": message_id}))
    except Exception as exc:  # like analytics: the e-mail must never break the user flow
        log.warning("trip-complete e-mail failed: %s", exc)


def run(trip_id):
    trip = db.get_trip(trip_id)
    if not trip:
        raise ValueError(f"trip {trip_id} not found")
    started = time.time()
    try:
        members = [m for m in db.list_members(trip_id) if m.get("submitted")]
        preferences = [json.loads(m["preferencesJson"]) for m in members]
        if len(preferences) < 2:
            raise ValueError("at least 2 members must submit preferences")

        places = _load_places(trip["destination"])
        if not places:
            raise ValueError(f"no places available for {trip['destination']}")
        places_by_id = {p["id"]: p for p in places}

        days = trip_days(trip)
        per_day = group_places_per_day(preferences)
        result = score(places, preferences, max_places=days * per_day)
        plan = schedule(places_by_id, result["selectedPlaceIds"], days, per_day)
        itinerary, meta = write_itinerary(trip["destination"], plan, places_by_id, result, preferences, places)

        meta.update({"conflicts": result["conflicts"], "selectedPlaceIds": result["selectedPlaceIds"],
                     "placesPerDay": per_day, "durationS": round(time.time() - started, 2)})
        version = db.save_itinerary(trip_id, itinerary, meta)
        _email_if_complete(trip, itinerary, places_by_id, members)   # before "done": the UI then sees emailSent
        db.finish_generation(trip_id, "done", version=version)
        _write_analytics(trip, itinerary, meta, result, len(preferences), version)
        log.info(json.dumps({"event": "itinerary_generated", "tripId": trip_id, "version": version,
                             "groupScore": itinerary["groupScore"], "llm": meta.get("mode"),
                             "durationS": meta["durationS"]}))
        return {"status": "done", "version": version}
    except Exception as exc:
        log.exception("generation failed for %s", trip_id)
        db.finish_generation(trip_id, "failed", error=str(exc))
        return {"status": "failed", "error": str(exc)}


def handler(event, context=None):
    return run(event["tripId"])
