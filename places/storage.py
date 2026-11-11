"""LOAD step and storage helpers.

* DynamoDB table tripplanner-places = serving cache (PK destination, SK placeId),
  every item expires automatically through the DynamoDB TTL attribute expiresAt.
* S3 data lake bucket = landing zone (raw/) and curated zone (curated/),
  the same zone pattern as Lab 10.1.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from functools import lru_cache

import boto3

log = logging.getLogger(__name__)

DEFAULT_TTL_DAYS = 7


@lru_cache(maxsize=None)
def _resource(name):
    return boto3.resource(name)


@lru_cache(maxsize=None)
def _client(name):
    return boto3.client(name)


def reset_clients():
    """Used by tests (moto) so each test gets fresh clients."""
    _resource.cache_clear()
    _client.cache_clear()
    get_api_key.cache_clear()


def _places_table():
    return _resource("dynamodb").Table(os.environ["PLACES_TABLE"])


def slug(destination):
    return destination.strip().lower().replace(" ", "-")


# ---------------------------------------------------------------- DynamoDB cache

def save_places(destination, places, ttl_days=None):
    ttl_days = ttl_days or int(os.environ.get("PLACES_TTL_DAYS", DEFAULT_TTL_DAYS))
    expires_at = int(time.time()) + ttl_days * 86400
    with _places_table().batch_writer(overwrite_by_pkeys=["destination", "placeId"]) as batch:
        for p in places:
            batch.put_item(Item={
                "destination": destination,
                "placeId": p["id"],
                "category": p["category"],
                "name": p["name"],
                "placeJson": json.dumps(p, ensure_ascii=False),
                "expiresAt": expires_at,
            })
    return expires_at


def get_places(destination):
    """Return the non-expired cached places for a destination ([] if none).

    TTL deletion in DynamoDB is lazy (can take up to ~48 h), so we also filter
    expired items here.
    """
    now = int(time.time())
    table = _places_table()
    items, kwargs = [], {"KeyConditionExpression": "destination = :d",
                         "ExpressionAttributeValues": {":d": destination}}
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return [json.loads(i["placeJson"]) for i in items if int(i.get("expiresAt", 0)) > now]


# ---------------------------------------------------------------- S3 data lake

def _bucket():
    return os.environ.get("DATALAKE_BUCKET")


def put_s3(key, body):
    bucket = _bucket()
    if not bucket:
        log.info("DATALAKE_BUCKET not set, skipping s3://%s", key)
        return None
    _client("s3").put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"),
                             ContentType="application/json")
    return f"s3://{bucket}/{key}"


def write_raw(destination, source, raw):
    """Landing zone: the untouched payload, partitioned Hive-style."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    key = f"raw/places/source={source}/destination={slug(destination)}/{ts}.json"
    return put_s3(key, json.dumps(raw, ensure_ascii=False))


def write_curated(destination, places):
    """Curated zone: one JSON object per line (JSON Lines) so Athena can query it."""
    lines = "\n".join(json.dumps({**p, "destination": destination}, ensure_ascii=False) for p in places)
    return put_s3(f"curated/places/{slug(destination)}.jsonl", lines + "\n")


# ---------------------------------------------------------------- Secrets Manager

@lru_cache(maxsize=1)
def get_api_key():
    """Read the OpenTripMap key from Secrets Manager (never from code or env)."""
    secret_id = os.environ.get("OPENTRIPMAP_SECRET_ARN")
    if not secret_id:
        return None
    try:
        value = _client("secretsmanager").get_secret_value(SecretId=secret_id).get("SecretString", "")
    except Exception as exc:  # secret without a value yet, or no permission
        log.warning("could not read OpenTripMap key: %s", exc)
        return None
    value = value.strip()
    if value.startswith("{"):  # also accept {"api_key": "..."}
        value = json.loads(value).get("api_key", "")
    return value or None
