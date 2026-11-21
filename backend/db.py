"""DynamoDB access for trips, members and itineraries (owner: Anna).

Tables (created by Terraform, names injected as environment variables):
  tripplanner-trips        PK tripId
  tripplanner-members      PK tripId, SK memberId
                           GSI byMember: PK memberId (Cognito sub), SK joinedAt -> "my trips"
  tripplanner-itineraries  PK tripId, SK version
Complex objects (preferences, itinerary) are stored as JSON strings: simple,
readable in the console, and no float/Decimal conversions.
"""

import json
import os
import time
from functools import lru_cache

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError


@lru_cache(maxsize=None)
def _dynamodb():
    return boto3.resource("dynamodb")


def reset_clients():
    _dynamodb.cache_clear()


def _table(env_name):
    return _dynamodb().Table(os.environ[env_name])


def now():
    return int(time.time())


# ------------------------------------------------------------------ trips

def put_trip(trip):
    _table("TRIPS_TABLE").put_item(Item=trip, ConditionExpression="attribute_not_exists(tripId)")


def get_trip(trip_id):
    return _table("TRIPS_TABLE").get_item(Key={"tripId": trip_id}).get("Item")


def start_generation(trip_id):
    """Atomically move status -> generating. Returns False if already generating.

    The ConditionExpression prevents two clicks from launching two LLM runs.
    """
    try:
        _table("TRIPS_TABLE").update_item(
            Key={"tripId": trip_id},
            UpdateExpression="SET #s = :g, updatedAt = :t REMOVE #e",
            ConditionExpression="#s IN (:c, :d, :f)",
            ExpressionAttributeNames={"#s": "status", "#e": "error"},
            ExpressionAttributeValues={":g": "generating", ":c": "collecting", ":d": "done",
                                       ":f": "failed", ":t": now()},
        )
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def finish_generation(trip_id, status, version=None, error=None):
    names = {"#s": "status"}
    values = {":s": status, ":t": now()}
    expr = "SET #s = :s, updatedAt = :t"
    if version is not None:
        expr += ", latestVersion = :v"
        values[":v"] = version
    if error:
        expr += ", #e = :e"
        names["#e"] = "error"
        values[":e"] = error[:300]
    _table("TRIPS_TABLE").update_item(Key={"tripId": trip_id}, UpdateExpression=expr,
                                      ExpressionAttributeNames=names, ExpressionAttributeValues=values)


def mark_notified(trip_id):
    """Remember that the trip-complete e-mail was sent (it is sent only once per trip)."""
    _table("TRIPS_TABLE").update_item(Key={"tripId": trip_id}, UpdateExpression="SET notifiedAt = :t",
                                      ExpressionAttributeValues={":t": now()})


# ------------------------------------------------------------------ members

def put_member(member):
    _table("MEMBERS_TABLE").put_item(Item=member)


def get_member(trip_id, member_id):
    if not member_id:
        return None
    return _table("MEMBERS_TABLE").get_item(Key={"tripId": trip_id, "memberId": member_id}).get("Item")


def list_members(trip_id):
    resp = _table("MEMBERS_TABLE").query(KeyConditionExpression=Key("tripId").eq(trip_id))
    return resp.get("Items", [])


def list_memberships(member_id, limit=50):
    """Trips this user belongs to, newest first, from the byMember GSI (one Query, no Scan)."""
    resp = _table("MEMBERS_TABLE").query(IndexName="byMember",
                                         KeyConditionExpression=Key("memberId").eq(member_id),
                                         ScanIndexForward=False, Limit=limit)
    return resp["Items"]


def get_trips(trip_ids):
    """Several trips in one BatchGetItem call -> {tripId: trip}."""
    name = os.environ["TRIPS_TABLE"]
    found = {}
    keys = [{"tripId": t} for t in dict.fromkeys(trip_ids)]
    for i in range(0, len(keys), 100):              # BatchGetItem accepts up to 100 keys
        request = {name: {"Keys": keys[i:i + 100]}}
        while request:
            resp = _dynamodb().batch_get_item(RequestItems=request)
            for item in resp["Responses"].get(name, []):
                found[item["tripId"]] = item
            request = resp.get("UnprocessedKeys") or None   # retry what DynamoDB throttled
    return found


def save_preferences(trip_id, member_id, preferences):
    _table("MEMBERS_TABLE").update_item(
        Key={"tripId": trip_id, "memberId": member_id},
        UpdateExpression="SET preferencesJson = :p, submitted = :s, submittedAt = :t",
        ExpressionAttributeValues={":p": json.dumps(preferences, ensure_ascii=False), ":s": True,
                                   ":t": now()},
    )


def set_member_profile(trip_id, member_id, profile):
    """Traveller profile from the K-Means model, stored once so reads never call SageMaker."""
    _table("MEMBERS_TABLE").update_item(
        Key={"tripId": trip_id, "memberId": member_id},
        UpdateExpression="SET profileJson = :p",
        ExpressionAttributeValues={":p": json.dumps(profile, ensure_ascii=False)},
    )


def member_profile(member):
    raw = member.get("profileJson")
    return json.loads(raw) if raw else None


# ------------------------------------------------------------------ itineraries

def save_itinerary(trip_id, itinerary, meta):
    version = int(time.time() * 1000)   # milliseconds: sortable, newest = highest
    _table("ITINERARIES_TABLE").put_item(Item={
        "tripId": trip_id,
        "version": version,
        "itineraryJson": json.dumps(itinerary, ensure_ascii=False),
        "metaJson": json.dumps(meta, ensure_ascii=False, default=str),
        "groupScore": str(itinerary.get("groupScore")),
        "createdAt": now(),
    })
    return version


def get_latest_itinerary(trip_id):
    resp = _table("ITINERARIES_TABLE").query(
        KeyConditionExpression=Key("tripId").eq(trip_id), ScanIndexForward=False, Limit=1)
    items = resp.get("Items", [])
    if not items:
        return None
    item = items[0]
    return {"version": int(item["version"]), "createdAt": int(item["createdAt"]),
            "itinerary": json.loads(item["itineraryJson"]), "meta": json.loads(item.get("metaJson", "{}"))}
