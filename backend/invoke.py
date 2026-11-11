"""Invoke the other Lambdas (async 'Event' or sync 'RequestResponse').

LOCAL_MODE=1 (local server / tests) runs the target handler in-process instead,
so the whole app can run on a laptop without AWS.
"""

import json
import os
import threading
from functools import lru_cache

import boto3


@lru_cache(maxsize=1)
def _lambda():
    return boto3.client("lambda")


def _local_handler(env_name):
    if env_name == "PLACES_FUNCTION_NAME":
        from places.fetcher import handler
    elif env_name == "GENERATOR_FUNCTION_NAME":
        from backend.worker import handler
    else:
        raise ValueError(env_name)
    return handler


def invoke(env_name, payload, wait=False):
    """env_name: name of the env var that holds the target function name."""
    if os.environ.get("LOCAL_MODE") == "1":
        handler = _local_handler(env_name)
        if wait or os.environ.get("LOCAL_ASYNC", "1") == "0":
            return handler(payload, None)
        threading.Thread(target=handler, args=(payload, None), daemon=True).start()
        return None
    resp = _lambda().invoke(
        FunctionName=os.environ[env_name],
        InvocationType="RequestResponse" if wait else "Event",
        Payload=json.dumps(payload).encode("utf-8"),
    )
    if wait:
        return json.loads(resp["Payload"].read() or b"null")
    return None
