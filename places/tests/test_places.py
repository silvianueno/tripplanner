"""Places ETL + scheduler tests (Silvia's first deliverable)."""

import json

import boto3
import pytest

from places import fetcher, opentripmap, scheduler, storage, transform
from places.categories import CATEGORIES

CITIES = ["Barcelona", "Rome", "London"]


@pytest.mark.parametrize("city", CITIES)
def test_seed_files_follow_the_place_contract(city):
    seed = fetcher.load_seed(city)
    assert seed and seed["destination"] == city
    for p in seed["places"]:
        assert set(p) == {"id", "name", "category", "lat", "lon", "rating", "priceLevel", "durationMin", "description"}
        assert p["category"] in CATEGORIES
        assert p["priceLevel"] in (None, 1, 2, 3)
        assert -90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180


def test_kind_mapping_priorities():
    assert transform.map_kinds_to_category("cultural,urban_environment,gardens_and_parks") == "nature_outdoors"
    assert transform.map_kinds_to_category("interesting_places,museums,cultural") == "culture_museums"
    assert transform.map_kinds_to_category("tourist_facilities,foods,bars") == "nightlife"
    assert transform.map_kinds_to_category("natural,beaches") == "beaches"
    assert transform.map_kinds_to_category("banks") is None


def test_rating_conversion():
    assert transform.approx_rating(3) == 4.6
    assert transform.approx_rating("3h") == 4.8
    assert transform.approx_rating(7) == 4.8   # numeric heritage encoding
    assert transform.approx_rating(None) is None


def test_transform_cleans_and_dedupes():
    raw = {"features": [
        {"xid": "A", "name": "Sagrada Familia", "kinds": "religion,architecture", "rate": 7, "point": {"lat": 41.4, "lon": 2.17}},
        {"xid": "B", "name": "Sagrada Família", "kinds": "religion", "rate": 3, "point": {"lat": 41.4, "lon": 2.17}},
        {"xid": "C", "name": "", "kinds": "museums", "rate": 3, "point": {"lat": 41.4, "lon": 2.17}},
        {"xid": "D", "name": "Some Bank", "kinds": "banks", "rate": 1, "point": {"lat": 41.4, "lon": 2.17}},
    ], "details": {"A": {"wikipedia_extracts": {"text": "A basilica. " * 50}}}}
    places = transform.transform_opentripmap(raw)
    assert [p["id"] for p in places] == ["A"]
    assert places[0]["category"] == "history_landmarks"
    assert len(places[0]["description"]) <= transform.DESCRIPTION_MAX_CHARS + 3


def test_etl_without_api_key_uses_seed_and_loads_everything(aws):
    result = fetcher.run("barcelona")
    assert result["destination"] == "Barcelona" and result["source"] == "seed"
    assert result["count"] >= 20
    cached = storage.get_places("Barcelona")
    assert len(cached) == result["count"]
    s3 = boto3.client("s3")
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket="tripplanner-datalake-test")["Contents"]]
    assert any(k.startswith("raw/places/source=seed/destination=barcelona/") for k in keys)
    assert "curated/places/barcelona.jsonl" in keys
    body = s3.get_object(Bucket="tripplanner-datalake-test", Key="curated/places/barcelona.jsonl")["Body"].read()
    first = json.loads(body.decode().splitlines()[0])
    assert first["destination"] == "Barcelona"
    # second run is served from the cache
    assert fetcher.run("Barcelona")["status"] == "cached"


def test_etl_with_api_merges_thin_results_with_seed(aws, monkeypatch):
    sm = boto3.client("secretsmanager")
    arn = sm.create_secret(Name="tripplanner-opentripmap-api-key", SecretString="fake-key")["ARN"]
    monkeypatch.setenv("OPENTRIPMAP_SECRET_ARN", arn)
    storage.reset_clients()

    fake = {"geoname": {"lat": 41.4, "lon": 2.17}, "details": {},
            "features": [{"xid": "N1", "name": "Hidden Courtyard", "kinds": "historic", "rate": 2,
                          "point": {"lat": 41.38, "lon": 2.17}}]}
    monkeypatch.setattr(opentripmap, "fetch_city", lambda dest, key: fake)
    result = fetcher.run("Barcelona", force=True)
    assert result["source"] == "opentripmap+seed"
    ids = {p["id"] for p in storage.get_places("Barcelona")}
    assert "N1" in ids and "bcn-sagrada-familia" in ids


def test_unknown_city_without_api_returns_empty(aws):
    assert fetcher.run("Atlantis")["status"] == "empty"


def test_scheduler_groups_by_proximity_and_puts_nightlife_in_the_evening():
    seed = {p["id"]: p for p in fetcher.load_seed("Barcelona")["places"]}
    selected = ["bcn-sagrada-familia", "bcn-barceloneta", "bcn-sala-apolo", "bcn-park-guell",
                "bcn-bogatell", "bcn-mnac", "bcn-bunkers", "bcn-carrer-blai"]
    days = scheduler.schedule(seed, selected, days=2, per_day=4)
    assert [d["day"] for d in days] == [1, 2]
    all_ids = [i["placeId"] for d in days for i in d["items"]]
    assert sorted(all_ids) == sorted(selected)
    for d in days:
        times = [i["time"] for i in d["items"]]
        assert times == sorted(times, key=["morning", "afternoon", "evening"].index)
        for i in d["items"]:
            if seed[i["placeId"]]["category"] == "nightlife":
                assert i["time"] == "evening"
    # Montjuïc / Poble-sec places should share a day (they are < 2 km apart)
    day_of = {i["placeId"]: d["day"] for d in days for i in d["items"]}
    assert day_of["bcn-mnac"] == day_of["bcn-carrer-blai"]


def test_scheduler_keeps_variety_inside_a_day():
    seed = {p["id"]: p for p in fetcher.load_seed("Barcelona")["places"]}
    selected = ["bcn-barceloneta", "bcn-nova-icaria", "bcn-bogatell", "bcn-ciutadella",
                "bcn-sagrada-familia", "bcn-port-olimpic", "bcn-el-born", "bcn-picasso-museum"]
    for day in scheduler.schedule(seed, selected, days=2, per_day=4):
        beaches = [i for i in day["items"] if seed[i["placeId"]]["category"] == "beaches"]
        assert len(beaches) <= 2


def test_haversine_known_distance():
    sagrada = {"lat": 41.4036, "lon": 2.1744}
    barceloneta = {"lat": 41.3784, "lon": 2.1925}
    assert 3.0 < scheduler.haversine_km(sagrada, barceloneta) < 3.5
