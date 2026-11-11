"""API tests against mocked DynamoDB/S3 (Anna's first deliverable) + full end-to-end flow."""

import json

import boto3

from backend import api
from places.categories import CATEGORIES


def call(method, path_template, body=None, member=None, query=None, **path):
    event = {"routeKey": f"{method} {path_template}", "pathParameters": path or None,
             "queryStringParameters": query, "headers": {"x-member-id": member} if member else {},
             "body": json.dumps(body) if body is not None else None}
    resp = api.handler(event)
    return resp["statusCode"], json.loads(resp["body"])


def prefs_body(**interests):
    base = {c: 5 for c in CATEGORIES}
    base.update(interests)
    return {"interests": base, "pace": "moderate", "budget": "medium", "swipes": []}


def create_trip(dest="Barcelona"):
    status, body = call("POST", "/trips", {"destination": dest, "startDate": "2026-12-04",
                                            "endDate": "2026-12-05", "creatorName": "Alejandra"})
    assert status == 201, body
    return body


def test_full_flow_create_join_prefs_generate(aws):
    trip = create_trip()
    tid, creator, token = trip["tripId"], trip["memberId"], trip["inviteToken"]
    assert trip["inviteLink"] == f"https://example.test/?trip={tid}&token={token}"

    status, joined = call("POST", "/trips/{id}/join", {"name": "Anna", "token": token}, id=tid)
    assert status == 201
    anna = joined["memberId"]

    # places were loaded by the async ETL triggered on trip creation
    status, places = call("GET", "/places", member=anna, query={"tripId": tid})
    assert status == 200 and places["status"] == "ready" and 10 <= len(places["places"]) <= 20
    first = places["places"][0]["id"]

    body = prefs_body(culture_museums=10, nightlife=0)
    body["swipes"] = [{"placeId": first, "liked": True}]
    assert call("POST", "/trips/{id}/preferences", body, member=creator, id=tid)[0] == 200

    # only one member submitted -> cannot generate yet
    assert call("POST", "/trips/{id}/generate", {}, member=creator, id=tid)[0] == 409

    body = prefs_body(culture_museums=0, nightlife=10, beaches=9)
    body["freeText"] = "I want a beach day but no museums"
    status, saved = call("POST", "/trips/{id}/preferences", body, member=anna, id=tid)
    assert status == 200 and saved["freeTextParsed"]["avoid"] == ["museums"]

    # Anna is not the creator
    assert call("POST", "/trips/{id}/generate", {}, member=anna, id=tid)[0] == 403

    status, gen = call("POST", "/trips/{id}/generate", {}, member=creator, id=tid)
    assert status == 202 and gen["status"] == "generating"

    status, state = call("GET", "/trips/{id}", member=anna, id=tid)
    assert status == 200 and state["status"] == "done", state
    it = state["itinerary"]
    assert [d["day"] for d in it["days"]] == [1, 2]
    for d in it["days"]:
        for item in d["items"]:
            assert item["time"] in ("morning", "afternoon", "evening")
            assert item["placeId"] in state["placeDetails"]
            assert item["description"]
    assert 0 <= it["groupScore"] <= 1 and it["tradeoffs"]
    assert set(it["memberSatisfaction"]) == {creator, anna}
    assert state["itineraryMeta"]["llmMode"] == "mock"
    assert "inviteLink" not in state           # only the creator sees the invite link

    # analytics record landed in the data lake
    keys = [o["Key"] for o in boto3.client("s3").list_objects_v2(Bucket="tripplanner-datalake-test")["Contents"]]
    assert any(k.startswith(f"analytics/itineraries/{tid}-") for k in keys)


def test_authorization_rules(aws):
    trip = create_trip()
    tid = trip["tripId"]
    assert call("GET", "/trips/{id}", id=tid)[0] == 403                          # no header
    assert call("GET", "/trips/{id}", member="m-intruder", id=tid)[0] == 403     # not a member
    assert call("POST", "/trips/{id}/join", {"name": "Eve", "token": "wrong"}, id=tid)[0] == 403
    assert call("GET", "/trips/{id}", member=trip["memberId"], id="nope")[0] == 404
    other = create_trip("Rome")
    assert call("GET", "/trips/{id}", member=other["memberId"], id=tid)[0] == 403  # member of another trip


def test_validation_errors(aws):
    bad = [
        {"destination": "Barcelona", "startDate": "2026-12-05", "endDate": "2026-12-01", "creatorName": "A"},
        {"destination": "Barcelona", "startDate": "2026-12-01", "endDate": "2026-12-20", "creatorName": "A"},
        {"destination": "", "startDate": "2026-12-01", "endDate": "2026-12-02", "creatorName": "A"},
        {"destination": "Rome", "startDate": "tomorrow", "endDate": "2026-12-02", "creatorName": "A"},
    ]
    for body in bad:
        assert call("POST", "/trips", body)[0] == 400
    trip = create_trip()
    tid, me = trip["tripId"], trip["memberId"]
    wrong = prefs_body()
    del wrong["interests"]["beaches"]
    assert call("POST", "/trips/{id}/preferences", wrong, member=me, id=tid)[0] == 400
    wrong = prefs_body(food=11)
    assert call("POST", "/trips/{id}/preferences", wrong, member=me, id=tid)[0] == 400
    wrong = prefs_body()
    wrong["pace"] = "fast"
    assert call("POST", "/trips/{id}/preferences", wrong, member=me, id=tid)[0] == 400


def test_generation_failure_is_reported(aws, monkeypatch):
    trip = create_trip()
    tid, creator = trip["tripId"], trip["memberId"]
    _, joined = call("POST", "/trips/{id}/join", {"name": "Anna", "token": trip["inviteToken"]}, id=tid)
    for m in (creator, joined["memberId"]):
        call("POST", "/trips/{id}/preferences", prefs_body(), member=m, id=tid)

    import backend.worker as worker
    original = worker.score

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "score", broken)
    call("POST", "/trips/{id}/generate", {}, member=creator, id=tid)
    _, state = call("GET", "/trips/{id}", member=creator, id=tid)
    assert state["status"] == "failed" and "boom" in state["error"]
    # the creator can retry after a failure
    monkeypatch.setattr(worker, "score", original)
    assert call("POST", "/trips/{id}/generate", {}, member=creator, id=tid)[0] == 202
    _, state = call("GET", "/trips/{id}", member=creator, id=tid)
    assert state["status"] == "done" and state["error"] is None


def test_unknown_route(aws):
    assert api.handler({"routeKey": "DELETE /everything"})["statusCode"] == 404
