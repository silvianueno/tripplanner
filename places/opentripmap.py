"""EXTRACT step: download raw points of interest from the OpenTripMap API.

OpenTripMap (https://dev.opentripmap.com) aggregates OpenStreetMap, Wikidata and
Wikipedia data. Its terms explicitly allow caching, which is what we do in
DynamoDB. Free tier: about 1,000 requests per day, so we cache aggressively.

Only the standard library is used (urllib) so the Lambda zip stays tiny.
"""

import json
import logging
import time
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

BASE_URL = "https://api.opentripmap.com/0.1/en/places"
TIMEOUT_S = 10
SEARCH_RADIUS_M = 8000
MAX_DETAIL_CALLS = 30          # each detail call costs one request of the daily quota
PAUSE_BETWEEN_CALLS_S = 0.25   # stay well under the API rate limit


class OpenTripMapError(Exception):
    pass


def _get(path, params, api_key):
    query = urllib.parse.urlencode({**params, "apikey": api_key})
    url = f"{BASE_URL}/{path}?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": "tripplanner-student-project/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # network error, HTTP 4xx/5xx, bad JSON
        raise OpenTripMapError(f"GET {path} failed: {exc}") from exc


def fetch_city(destination, api_key):
    """Return a dict with the raw API responses for one city.

    The raw payload is saved untouched in the S3 landing zone (raw/), so we can
    always re-run the transformation without spending API quota again.
    """
    geo = _get("geoname", {"name": destination}, api_key)
    if geo.get("status") != "OK" or "lat" not in geo:
        raise OpenTripMapError(f"City not found: {destination}")

    lat, lon = geo["lat"], geo["lon"]
    common = {"radius": SEARCH_RADIUS_M, "lat": lat, "lon": lon, "format": "json"}

    # Two searches: famous sights (high rate) and everyday places (food, shops, bars).
    sights = _get("radius", {**common, "kinds": "interesting_places", "rate": "3", "limit": 120}, api_key)
    time.sleep(PAUSE_BETWEEN_CALLS_S)
    everyday = _get(
        "radius",
        {**common, "kinds": "foods,shops,amusements,nightclubs,beaches", "rate": "1", "limit": 80},
        api_key,
    )

    features = _dedupe_by_xid((sights or []) + (everyday or []))
    features.sort(key=lambda f: _rate_value(f.get("rate")), reverse=True)

    # Detail calls give us the Wikipedia description. Only for the best places.
    details = {}
    for feat in features[:MAX_DETAIL_CALLS]:
        xid = feat.get("xid")
        if not xid:
            continue
        time.sleep(PAUSE_BETWEEN_CALLS_S)
        try:
            details[xid] = _get(f"xid/{xid}", {}, api_key)
        except OpenTripMapError as exc:
            log.warning("detail failed for %s: %s", xid, exc)

    return {"geoname": geo, "features": features, "details": details}


def _dedupe_by_xid(features):
    seen, out = set(), []
    for f in features:
        xid = f.get("xid")
        if xid and xid not in seen:
            seen.add(xid)
            out.append(f)
    return out


def _rate_value(rate):
    """OpenTripMap rate: 1..3, plus 'h' (heritage) encoded as 5..7 or '3h'."""
    if rate is None:
        return 0
    text = str(rate)
    heritage = text.endswith("h")
    try:
        value = int(text.rstrip("h"))
    except ValueError:
        return 0
    if value > 3:          # numeric heritage encoding: 5,6,7 -> 1h,2h,3h
        value, heritage = value - 4, True
    return value + (0.5 if heritage else 0)
