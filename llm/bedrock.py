"""Thin wrapper around Amazon Bedrock's Converse API.

The Converse API is model-agnostic: the same code works with Amazon Nova,
Anthropic Claude, Llama, etc. The model is chosen with the BEDROCK_MODEL_ID
environment variable (set by Terraform).

LLM_MODE=mock disables Bedrock completely (local development, tests, or an
AWS Academy account where Bedrock is blocked). Every caller has a rule-based
fallback, so the app keeps working when the LLM is unavailable.
"""

import json
import logging
import os
import re
from functools import lru_cache

import boto3
from botocore.config import Config

log = logging.getLogger(__name__)

DEFAULT_MODEL_ID = "amazon.nova-lite-v1:0"


def llm_mode():
    return os.environ.get("LLM_MODE", "bedrock").lower()


@lru_cache(maxsize=1)
def _client():
    return boto3.client(
        "bedrock-runtime",
        config=Config(read_timeout=60, connect_timeout=5, retries={"max_attempts": 2, "mode": "standard"}),
    )


def reset_client():
    _client.cache_clear()


def extract_json(text):
    """Models sometimes wrap JSON in ```json fences or add a sentence. Be tolerant."""
    if not text:
        return None
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def converse_json(system_prompt, user_prompt, max_tokens=1200, temperature=0.3):
    """Ask the model for a JSON object. Returns (dict | None, info dict)."""
    if llm_mode() != "bedrock":
        return None, {"mode": "mock"}
    model_id = os.environ.get("BEDROCK_MODEL_ID", DEFAULT_MODEL_ID)
    try:
        resp = _client().converse(
            modelId=model_id,
            system=[{"text": system_prompt}],
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
        )
        text = "".join(part.get("text", "") for part in resp["output"]["message"]["content"])
        usage = resp.get("usage", {})
        parsed = extract_json(text)
        info = {"mode": "bedrock", "model": model_id,
                "inputTokens": usage.get("inputTokens"), "outputTokens": usage.get("outputTokens")}
        if parsed is None:
            log.warning("Bedrock answer was not valid JSON: %.200s", text)
            info["mode"] = "fallback"
            info["reason"] = "invalid_json"
        return parsed, info
    except Exception as exc:  # AccessDenied (Academy SCP), throttling, timeout...
        log.warning("Bedrock call failed, using fallback: %s", exc)
        return None, {"mode": "fallback", "model": model_id, "reason": type(exc).__name__}
