"""Lambda tripplanner-places-fetcher: the ETL pipeline for candidate places.

    Extract  -> OpenTripMap API (or curated seed file if no key / API fails)
    Land     -> S3 raw/        (untouched payload, for audit and re-processing)
    Transform-> clean, normalize categories, dedupe, balance
    Load     -> DynamoDB cache with TTL  +  S3 curated/ (JSON Lines for Athena)

Triggered asynchronously by POST /trips, and synchronously by the generator
as a safety net if the cache is empty.
"""

import json
import logging
import os
from pathlib import Path

from places import opentripmap, storage, transform

log = logging.getLogger()
log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

SEED_DIR = Path(__file__).parent / "seed"
MIN_PLACES = 15

ALIASES = {
    "barcelona": "Barcelona", "bcn": "Barcelona",
    "rome": "Rome", "roma": "Rome",
    "london": "London", "londres": "London",
}


def normalize_destination(name):
    """English city name used as DynamoDB key (contract: 'Barcelona', 'Rome', 'London')."""
    clean = " ".join((name or "").split())
    return ALIASES.get(clean.lower(), clean.title())


def load_seed(destination):
    path = SEED_DIR / f"{storage.slug(destination)}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def extract(destination):
    """Return (source, raw_payload, places). Tries the API first, then the seed."""
    seed = load_seed(destination)
    api_key = storage.get_api_key()
    if api_key:
        try:
            raw = opentripmap.fetch_city(destination, api_key)
            places = transform.transform_opentripmap(raw)
            if seed and len(places) < MIN_PLACES:
                places = transform.merge(places, seed["places"])
                return "opentripmap+seed", raw, places
            return "opentripmap", raw, places
        except opentripmap.OpenTripMapError as exc:
            log.warning("OpenTripMap failed for %s, falling back to seed: %s", destination, exc)
    if seed:
        return "seed", seed, transform.clean_and_balance(seed["places"])
    return "none", {}, []


def run(destination, force=False):
    destination = normalize_destination(destination)
    if not force:
        cached = storage.get_places(destination)
        if len(cached) >= MIN_PLACES:
            return {"destination": destination, "status": "cached", "count": len(cached)}

    source, raw, places = extract(destination)
    raw_uri = storage.write_raw(destination, source, raw) if raw else None
    if places:
        storage.save_places(destination, places)
        curated_uri = storage.write_curated(destination, places)
    else:
        curated_uri = None

    result = {"destination": destination, "status": "loaded" if places else "empty",
              "source": source, "count": len(places), "raw": raw_uri, "curated": curated_uri}
    log.info(json.dumps({"event": "places_etl", **result}))
    return result


def handler(event, context=None):
    return run(event["destination"], force=bool(event.get("force", False)))
