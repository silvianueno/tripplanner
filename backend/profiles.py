"""Traveller profiles from the K-Means model (owner: Silvia, used by Anna's API).

When a traveller saves her preferences, the API asks the SageMaker Serverless endpoint
which profile she belongs to ("Foodie & night owl", "Beach lover"...) and stores it in
DynamoDB, so it is asked ONCE per traveller and every later read is free.

  PROFILES_ENDPOINT set  -> SageMaker endpoint (AWS)
  PROFILES_LOCAL = "1"   -> the same inference code in-process (local_server.py, tests)
  neither                -> feature off: no profiles, the app works as before

Never blocks the app: short timeouts, no retries, and on any error the traveller simply has
no profile yet (GET /trips/{id} tries again later, one traveller per request).
"""

import json
import logging
import os
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config

from ml.profiles import inference

log = logging.getLogger(__name__)
LOCAL_MODEL = Path(__file__).resolve().parent.parent / "ml" / "model" / "profiles.json"


@lru_cache(maxsize=None)
def _runtime():
    # The API Lambda must answer within API Gateway's ~30 s, even on a serverless cold start.
    return boto3.client("sagemaker-runtime", config=Config(
        connect_timeout=2, read_timeout=10, retries={"total_max_attempts": 1}))


@lru_cache(maxsize=None)
def _local_model():
    return json.loads(LOCAL_MODEL.read_text(encoding="utf-8"))


def reset_clients():
    _runtime.cache_clear()
    _local_model.cache_clear()


def enabled():
    return bool(os.environ.get("PROFILES_ENDPOINT")) or os.environ.get("PROFILES_LOCAL") == "1"


def assign(preferences):
    """preferences: the stored dict (interests, pace, budget...) -> {"id", "name", "emoji"} or None."""
    if not enabled():
        return None
    payload = {"interests": preferences.get("interests", {}), "pace": preferences.get("pace"),
               "budget": preferences.get("budget")}
    try:
        endpoint = os.environ.get("PROFILES_ENDPOINT")
        if endpoint:
            resp = _runtime().invoke_endpoint(EndpointName=endpoint, ContentType="application/json",
                                              Accept="application/json", Body=json.dumps(payload))
            result = json.loads(resp["Body"].read())
        else:
            result = inference.assign(_local_model(), payload)
        return {"id": int(result["profileId"]), "name": str(result["name"]), "emoji": str(result["emoji"])}
    except Exception:   # never break saving preferences because of the model
        log.warning("traveller profile unavailable", exc_info=True)
        return None
