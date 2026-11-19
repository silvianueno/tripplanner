"""Trip-complete e-mails with Amazon SNS (owner: Anna).

Pub/sub with message filtering (theory: Cloud Services 2 -> SNS):
  * ONE topic, created by Terraform (infra/notifications.tf), name in TRIP_TOPIC_ARN.
  * When a traveller creates or joins a trip, the API subscribes their e-mail (from the
    verified Cognito token) with a filter policy on their own Cognito id:
        {"memberId": ["<sub>"]}
    The same person in several trips keeps ONE subscription: the policy never changes.
  * When the trip is complete (all N travellers answered and the itinerary is generated)
    the worker publishes ONE message whose attribute memberId lists the trip's members
    (type String.Array). SNS delivers it only to the subscriptions that match, i.e. the
    trip's travellers, and nobody sees the other travellers' e-mail addresses.

SNS e-mail subscriptions must be confirmed: AWS sends a "Subscription Confirmation" e-mail
the first time an address is subscribed, and only confirmed addresses receive messages.
Without TRIP_TOPIC_ARN (local server) nothing is sent; in local mode the e-mail is printed.
"""

import json
import logging
import os
from functools import lru_cache

import boto3

log = logging.getLogger(__name__)

TIMES = [("morning", "Morning"), ("afternoon", "Afternoon"), ("evening", "Evening")]


@lru_cache(maxsize=1)
def _sns():
    return boto3.client("sns")


def reset_client():
    _sns.cache_clear()


def _topic():
    return os.environ.get("TRIP_TOPIC_ARN", "")


def subscribe(email, member_id):
    """Subscribe a traveller's e-mail (idempotent). Never raises: e-mail is a bonus, not a blocker."""
    if not _topic() or not email:
        return None
    try:
        resp = _sns().subscribe(
            TopicArn=_topic(), Protocol="email", Endpoint=email.strip().lower(),
            Attributes={"FilterPolicy": json.dumps({"memberId": [member_id]})},
            ReturnSubscriptionArn=True,
        )
        return resp.get("SubscriptionArn")
    except Exception as exc:
        log.warning("SNS subscribe failed for member %s: %s", member_id, exc)
        return None


def itinerary_email(trip, itinerary, places_by_id, members):
    """Plain-text e-mail (SNS e-mail subscriptions only deliver text) -> (subject, body)."""
    names = {m["memberId"]: m.get("name", "") for m in members}
    lines = [
        f"Hi {', '.join(n for n in names.values() if n) or 'everyone'}!",
        "",
        f"All {len(members)} travellers have answered, so your itinerary for {trip['destination']} "
        f"({trip['startDate']} -> {trip['endDate']}) is ready.",
        "",
    ]
    if itinerary.get("summary"):
        lines += [itinerary["summary"], ""]
    lines.append(f"Group score: {round((itinerary.get('groupScore') or 0) * 100)}%")
    for member_id, value in (itinerary.get("memberSatisfaction") or {}).items():
        lines.append(f"  - {names.get(member_id, member_id)}: {round(value * 100)}%")

    for day in itinerary["days"]:
        km = f"  (~{day['distanceKm']} km between stops)" if day.get("distanceKm") is not None else ""
        lines += ["", f"DAY {day['day']}{km}"]
        for key, label in TIMES:
            items = [i for i in day["items"] if i["time"] == key]
            if not items:
                continue
            lines.append(f"  {label}")
            for item in items:
                place = places_by_id.get(item["placeId"], {})
                lines.append(f"    * {place.get('name', item['placeId'])}: {item['description']}")

    if itinerary.get("tradeoffs"):
        lines += ["", "Compromises we made"]
        lines += [f"  - {t}" for t in itinerary["tradeoffs"]]

    base = os.environ.get("FRONTEND_URL", "").rstrip("/")
    if base:
        lines += ["", f"See it online: {base}/?trip={trip['tripId']}"]
    lines += ["", "Have a great trip!", "Group Trip Planner"]

    # SNS: subject in UTF-8, no line breaks, fewer than 100 characters.
    subject = f"Your itinerary for {trip['destination']} is ready"[:99]
    return subject, "\n".join(lines)


def publish_trip_complete(trip_id, member_ids, subject, body):
    """One message for the whole trip; the memberId filter delivers it to each traveller."""
    if not _topic():
        log.info("TRIP_TOPIC_ARN not set: trip-complete e-mail for %s not sent", trip_id)
        if os.environ.get("LOCAL_MODE") == "1":
            print(f"\n--- e-mail that SNS would send ({trip_id}) ---\nSubject: {subject}\n\n{body}\n", flush=True)
        return None
    resp = _sns().publish(
        TopicArn=_topic(), Subject=subject, Message=body,
        MessageAttributes={
            "memberId": {"DataType": "String.Array", "StringValue": json.dumps(member_ids)},
            "tripId": {"DataType": "String", "StringValue": trip_id},
        },
    )
    return resp["MessageId"]
