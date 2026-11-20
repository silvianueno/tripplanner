"""Group-satisfaction forecast with Amazon SageMaker Serverless Inference (owner: Silvia).

Before the organiser generates the itinerary, the API asks the model how
satisfied the LEAST satisfied traveller will be (0..1), so the app can warn
"your tastes are very different" before generating.

Optional by design (same idea as Bedrock -> mock): if SATISFACTION_ENDPOINT is
empty, or the endpoint fails or takes too long, forecast() returns None and the
app works exactly as before, just without the warning.
"""

import json
import logging
import os
from datetime import date
from functools import lru_cache

import boto3
from botocore.config import Config

from ml.features import build_features, to_csv_row

log = logging.getLogger()

LOW_BELOW = 0.45    # training data: mean 0.53, std 0.10 -> roughly the worst 20 %
HIGH_FROM = 0.60    # roughly the best 20 %
_MAX_CACHE = 500
_cache = {}         # (tripId, features) -> value; avoids paying again on every poll


@lru_cache(maxsize=None)
def _runtime():
    # Short timeouts and no retries: the API Lambda answers within API Gateway's
    # ~30 s even on a serverless cold start; if it is too slow we skip the warning.
    return boto3.client("sagemaker-runtime", config=Config(
        connect_timeout=2, read_timeout=10, retries={"total_max_attempts": 1}))


def reset_clients():
    _runtime.cache_clear()
    _cache.clear()


def enabled():
    return bool(os.environ.get("SATISFACTION_ENDPOINT"))


def level(value):
    if value < LOW_BELOW:
        return "low"
    return "high" if value >= HIGH_FROM else "medium"


def trip_days(trip):
    start, end = date.fromisoformat(trip["startDate"]), date.fromisoformat(trip["endDate"])
    return max(1, (end - start).days + 1)


def forecast(trip, members, available_places):
    """Returns {"minSatisfaction": 0.42, "level": "low"} or None."""
    if not enabled():
        return None
    endpoint = os.environ["SATISFACTION_ENDPOINT"]
    prefs = [json.loads(m["preferencesJson"]) for m in members
             if m.get("submitted") and m.get("preferencesJson")]
    if len(prefs) < 2:
        return None
    try:
        payload = to_csv_row(build_features(trip["destination"], trip_days(trip), prefs, available_places))
        key = (trip["tripId"], payload)
        if key not in _cache:
            resp = _runtime().invoke_endpoint(EndpointName=endpoint, ContentType="text/csv", Body=payload)
            raw = resp["Body"].read().decode().replace(",", " ").split()[0]
            if len(_cache) >= _MAX_CACHE:
                _cache.clear()
            _cache[key] = round(min(1.0, max(0.0, float(raw))), 2)
        value = _cache[key]
    except Exception:
        log.warning("Satisfaction forecast unavailable, continuing without it", exc_info=True)
        return None
    return {"minSatisfaction": value, "level": level(value)}
