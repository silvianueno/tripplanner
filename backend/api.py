"""Lambda tripplanner-api: one function behind API Gateway (HTTP API, payload v2).

Routes (contract section 4):
  POST /trips                    create trip (+ creator as first member, + groupSize), triggers place ETL
  POST /trips/{id}/join          join with name + invite token (409 when the trip already has groupSize members)
  POST /trips/{id}/preferences   save one member's preferences (free text -> LLM); the last of the
                                 groupSize answers starts the generation automatically (trip complete)
  GET  /places?tripId=           candidate places for the swipe cards
  POST /trips/{id}/generate      creator only, >= 2 members submitted; async, returns 202
  GET  /trips/{id}               trip, members, status, latest itinerary (frontend polls)
  GET  /trips                    "My trips": every trip the signed-in user belongs to (members GSI)

Authentication (who you are) = Amazon Cognito:
  * Every route has a JWT authorizer in API Gateway: requests without a valid Cognito
    ID token are rejected (401) before reaching this Lambda.
  * API Gateway passes the verified token claims in requestContext.authorizer.jwt.claims.
    The user's Cognito id (`sub`) is used as the memberId in every trip.
Authorisation (what you can do) = this code:
  * Joining a trip requires its random invite token -> proves you received the link.
  * Every other trip call requires the caller to be a member of THAT trip (otherwise 403).
  * Only the creator can generate (manually; the generation also starts by itself when the trip is complete).
Notifications = Amazon SNS (backend/notify.py): creating or joining a trip subscribes the user's e-mail;
when the trip is complete the worker e-mails the itinerary to every traveller.
"""

import base64
import json
import logging
import os
import secrets
import uuid
from decimal import Decimal

from backend import db, forecast, invoke, notify, profiles, validation
from llm.free_text import parse_free_text
from places import storage as places_storage
from places.fetcher import normalize_destination

log = logging.getLogger()
log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

MIN_MEMBERS_TO_GENERATE = 2
SWIPE_DECK_SIZE = 20


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def _json_default(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(type(value))


def response(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(body, default=_json_default, ensure_ascii=False)}


def _body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HttpError(400, "Body must be valid JSON") from None
    if not isinstance(data, dict):
        raise HttpError(400, "Body must be a JSON object")
    return data


def _user(event):
    """Identity verified by API Gateway's Cognito JWT authorizer -> {"sub", "email"}.

    The Lambda never reads identity from headers the browser could fake: only from the
    claims that API Gateway adds after checking the token signature, issuer, audience and expiry.
    """
    claims = (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {}).get("claims") or {}
    sub = claims.get("sub")
    if not sub:
        # Only possible if the route has no authorizer (misconfiguration): fail closed.
        raise HttpError(401, "Sign in required")
    return {"sub": sub, "email": claims.get("email", "")}


def _trip_or_404(trip_id):
    trip = db.get_trip(trip_id)
    if not trip:
        raise HttpError(404, "Trip not found")
    return trip


def _member_or_403(trip_id, event):
    member = db.get_member(trip_id, _user(event)["sub"])
    if not member:
        raise HttpError(403, "You are not a member of this trip")
    return member


def _invite_link(trip_id, token):
    base = os.environ.get("FRONTEND_URL", "").rstrip("/")
    return f"{base}/?trip={trip_id}&token={token}"


# ------------------------------------------------------------------ handlers

def create_trip(event, params):
    user = _user(event)
    destination, creator_name, start, end, group_size = validation.validate_new_trip(_body(event))
    destination = normalize_destination(destination)
    trip_id = uuid.uuid4().hex[:12]
    member_id = user["sub"]
    token = secrets.token_urlsafe(16)
    db.put_trip({"tripId": trip_id, "destination": destination, "startDate": start, "endDate": end,
                 "creatorMemberId": member_id, "inviteToken": token, "status": "collecting",
                 "groupSize": group_size, "createdAt": db.now()})
    db.put_member({"tripId": trip_id, "memberId": member_id, "name": creator_name,
                   "isCreator": True, "submitted": False, "joinedAt": db.now()})
    notify.subscribe(user["email"], member_id)
    # Places must exist before swipes: start the ETL now, asynchronously.
    invoke.invoke("PLACES_FUNCTION_NAME", {"destination": destination, "tripId": trip_id})
    return response(201, {"tripId": trip_id, "memberId": member_id, "inviteToken": token,
                          "inviteLink": _invite_link(trip_id, token), "destination": destination,
                          "groupSize": group_size})


def join_trip(event, params):
    user = _user(event)
    trip = _trip_or_404(params["id"])
    name, token = validation.validate_join(_body(event))
    if not secrets.compare_digest(token, trip["inviteToken"]):
        raise HttpError(403, "Invalid invite link")
    existing = db.get_member(trip["tripId"], user["sub"])
    if existing:
        # Same Cognito user opening the link again (or from another device): not a new member.
        return response(200, {"tripId": trip["tripId"], "memberId": existing["memberId"],
                              "destination": trip["destination"]})
    if trip["status"] == "generating":
        raise HttpError(409, "The itinerary is being generated, try again in a minute")
    group_size = trip.get("groupSize")      # None for trips created before groupSize existed
    if group_size and len(db.list_members(trip["tripId"])) >= int(group_size):
        raise HttpError(409, f"This trip is already full ({int(group_size)} travellers)")
    member_id = user["sub"]
    db.put_member({"tripId": trip["tripId"], "memberId": member_id, "name": name,
                   "isCreator": False, "submitted": False, "joinedAt": db.now()})
    notify.subscribe(user["email"], member_id)
    return response(201, {"tripId": trip["tripId"], "memberId": member_id, "destination": trip["destination"]})


def save_preferences(event, params):
    trip = _trip_or_404(params["id"])
    member = _member_or_403(trip["tripId"], event)
    prefs = validation.validate_preferences(_body(event))
    free_text = prefs.pop("freeText")
    prefs["freeTextParsed"] = parse_free_text(free_text) if free_text else {"avoid": [], "must": []}
    stored = {"memberId": member["memberId"], "name": member["name"], **prefs}
    if free_text:
        stored["freeText"] = free_text
    db.save_preferences(trip["tripId"], member["memberId"], stored)
    # Traveller profile (K-Means on SageMaker): asked once, stored in DynamoDB. None = feature off or failed.
    profile = profiles.assign(stored)
    if profile:
        db.set_member_profile(trip["tripId"], member["memberId"], profile)
    # Trip complete = this was the last of the groupSize answers -> generate without waiting for a click.
    # The worker then e-mails the itinerary to everyone (SNS). start_generation's lock avoids double runs.
    group_size = trip.get("groupSize")
    if group_size and not member.get("submitted"):
        submitted = [m for m in db.list_members(trip["tripId"]) if m.get("submitted")]
        if len(submitted) >= int(group_size) and db.start_generation(trip["tripId"]):
            invoke.invoke("GENERATOR_FUNCTION_NAME", {"tripId": trip["tripId"]})
    return response(200, {"saved": True, "freeTextParsed": prefs["freeTextParsed"], "profile": profile})


def get_places(event, params):
    trip_id = (event.get("queryStringParameters") or {}).get("tripId")
    if not trip_id:
        raise HttpError(400, "Query parameter 'tripId' is required")
    trip = _trip_or_404(trip_id)
    _member_or_403(trip_id, event)
    places = places_storage.get_places(trip["destination"])
    if not places:
        return response(200, {"status": "loading", "places": []})
    # Swipe deck: best rated places, but at least two of every category when possible.
    by_cat = {}
    for p in sorted(places, key=lambda p: p.get("rating") or 0, reverse=True):
        by_cat.setdefault(p["category"], []).append(p)
    deck = [p for cat in by_cat.values() for p in cat[:2]]
    rest = [p for p in sorted(places, key=lambda p: p.get("rating") or 0, reverse=True) if p not in deck]
    deck = (deck + rest)[:SWIPE_DECK_SIZE]
    return response(200, {"status": "ready", "destination": trip["destination"], "places": deck})


def generate(event, params):
    trip = _trip_or_404(params["id"])
    member = _member_or_403(trip["tripId"], event)
    if member["memberId"] != trip["creatorMemberId"]:
        raise HttpError(403, "Only the trip creator can generate the itinerary")
    submitted = [m for m in db.list_members(trip["tripId"]) if m.get("submitted")]
    if len(submitted) < MIN_MEMBERS_TO_GENERATE:
        raise HttpError(409, f"At least {MIN_MEMBERS_TO_GENERATE} members must submit their preferences first")
    if not db.start_generation(trip["tripId"]):
        raise HttpError(409, "The itinerary is already being generated")
    # Async: LLM calls can exceed API Gateway's ~30 s limit. The frontend polls GET /trips/{id}.
    invoke.invoke("GENERATOR_FUNCTION_NAME", {"tripId": trip["tripId"]})
    return response(202, {"status": "generating"})


def _backfill_one_profile(trip_id, submitted):
    """If a profile could not be assigned when saving (e.g. a cold start that timed out),
    try again for ONE traveller per request, so polling never multiplies model calls."""
    if not profiles.enabled():
        return
    for m in submitted:
        if not m.get("profileJson") and m.get("preferencesJson"):
            profile = profiles.assign(json.loads(m["preferencesJson"]))
            if profile:
                db.set_member_profile(trip_id, m["memberId"], profile)
                m["profileJson"] = json.dumps(profile, ensure_ascii=False)
            return


def get_trip(event, params):
    trip = _trip_or_404(params["id"])
    caller = _member_or_403(trip["tripId"], event)
    members = db.list_members(trip["tripId"])
    submitted = [m for m in members if m.get("submitted")]
    _backfill_one_profile(trip["tripId"], submitted)
    body = {
        "tripId": trip["tripId"], "destination": trip["destination"],
        "startDate": trip["startDate"], "endDate": trip["endDate"], "status": trip["status"],
        "error": trip.get("error"),
        "isCreator": caller["memberId"] == trip["creatorMemberId"],
        "me": {"memberId": caller["memberId"], "name": caller["name"], "submitted": bool(caller.get("submitted"))},
        "members": [{"memberId": m["memberId"], "name": m["name"], "submitted": bool(m.get("submitted")),
                     "isCreator": bool(m.get("isCreator")), "profile": db.member_profile(m)} for m in sorted(members, key=lambda m: (not m.get("isCreator"), m["joinedAt"]))],
        "submittedCount": len(submitted),
        "groupSize": trip.get("groupSize"),
        "emailSent": bool(trip.get("notifiedAt")),
        "canGenerate": len(submitted) >= MIN_MEMBERS_TO_GENERATE and trip["status"] != "generating",
        "itinerary": None,
    }
    if body["isCreator"]:
        body["inviteLink"] = _invite_link(trip["tripId"], trip["inviteToken"])
        body["inviteToken"] = trip["inviteToken"]
    # SageMaker: predicted satisfaction of the least happy traveller (None = no warning)
    if body["isCreator"] and body["canGenerate"] and forecast.enabled():
        n_places = len(places_storage.get_places(trip["destination"]))
        body["satisfactionForecast"] = forecast.forecast(trip, members, n_places)
    latest = db.get_latest_itinerary(trip["tripId"])
    if latest:
        ids = {i["placeId"] for d in latest["itinerary"]["days"] for i in d["items"]}
        conflict_ids = {c["placeId"] for c in latest["meta"].get("conflicts", [])}
        places = {p["id"]: p for p in places_storage.get_places(trip["destination"]) if p["id"] in ids | conflict_ids}
        body["itinerary"] = latest["itinerary"]
        body["itineraryMeta"] = {"version": latest["version"], "createdAt": latest["createdAt"],
                                 "llmMode": latest["meta"].get("mode"), "conflicts": latest["meta"].get("conflicts", [])}
        body["placeDetails"] = places
    return response(200, body)


def list_my_trips(event, params):
    """The trips of the signed-in user, on any device: a Query on the members GSI by Cognito sub."""
    user = _user(event)
    memberships = db.list_memberships(user["sub"])
    trips = db.get_trips([m["tripId"] for m in memberships])
    items = []
    for m in memberships:
        trip = trips.get(m["tripId"])
        if not trip:
            continue
        # Never the invite token here: the list is a summary, the link is shown inside the trip.
        items.append({"tripId": trip["tripId"], "destination": trip["destination"],
                      "startDate": trip["startDate"], "endDate": trip["endDate"], "status": trip["status"],
                      "name": m["name"], "isCreator": bool(m.get("isCreator")),
                      "submitted": bool(m.get("submitted")), "joinedAt": m["joinedAt"]})
    return response(200, {"trips": items})


ROUTES = {
    "POST /trips": create_trip,
    "POST /trips/{id}/join": join_trip,
    "POST /trips/{id}/preferences": save_preferences,
    "GET /places": get_places,
    "POST /trips/{id}/generate": generate,
    "GET /trips/{id}": get_trip,
    "GET /trips": list_my_trips,
}


def handler(event, context=None):
    route = event.get("routeKey", "")
    fn = ROUTES.get(route)
    if fn is None:
        return response(404, {"error": f"Unknown route {route}"})
    try:
        return fn(event, event.get("pathParameters") or {})
    except HttpError as exc:
        return response(exc.status, {"error": exc.message})
    except validation.ValidationError as exc:
        return response(400, {"error": str(exc)})
    except Exception:
        log.exception("Unhandled error on %s", route)
        return response(500, {"error": "Internal error, check CloudWatch logs"})
