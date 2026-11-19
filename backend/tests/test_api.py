"""API tests against mocked DynamoDB/S3 (Anna's first deliverable) + full end-to-end flow."""

import json

import boto3

from backend import api
from places.categories import CATEGORIES


ALEJANDRA, ANNA, EVE = "sub-alejandra", "sub-anna", "sub-eve"   # Cognito user ids (`sub`)


def call(method, path_template, body=None, user=None, query=None, **path):
    """Simulates API Gateway: `user` is the Cognito sub its JWT authorizer verified (None = no token)."""
    event = {"routeKey": f"{method} {path_template}", "pathParameters": path or None,
             "queryStringParameters": query, "headers": {},
             "body": json.dumps(body) if body is not None else None}
    if user:
        event["requestContext"] = {"authorizer": {"jwt": {"claims": {"sub": user, "email": f"{user}@example.test"}}}}
    resp = api.handler(event)
    return resp["statusCode"], json.loads(resp["body"])


def prefs_body(**interests):
    base = {c: 5 for c in CATEGORIES}
    base.update(interests)
    return {"interests": base, "pace": "moderate", "budget": "medium", "swipes": []}


def create_trip(dest="Barcelona", user=ALEJANDRA, group_size=5):
    # group_size 5 > the members these tests add: the trip never completes, generation stays manual
    status, body = call("POST", "/trips", {"destination": dest, "startDate": "2026-12-04", "endDate": "2026-12-05",
                                            "creatorName": "Alejandra", "groupSize": group_size}, user=user)
    assert status == 201, body
    return body


def test_full_flow_create_join_prefs_generate(aws):
    trip = create_trip()
    tid, creator, token = trip["tripId"], trip["memberId"], trip["inviteToken"]
    assert creator == ALEJANDRA                     # the memberId IS the Cognito user id
    assert trip["inviteLink"] == f"https://example.test/?trip={tid}&token={token}"

    status, joined = call("POST", "/trips/{id}/join", {"name": "Anna", "token": token}, user=ANNA, id=tid)
    assert status == 201
    anna = joined["memberId"]
    assert anna == ANNA

    # places were loaded by the async ETL triggered on trip creation
    status, places = call("GET", "/places", user=anna, query={"tripId": tid})
    assert status == 200 and places["status"] == "ready" and 10 <= len(places["places"]) <= 20
    first = places["places"][0]["id"]

    body = prefs_body(culture_museums=10, nightlife=0)
    body["swipes"] = [{"placeId": first, "liked": True}]
    assert call("POST", "/trips/{id}/preferences", body, user=creator, id=tid)[0] == 200

    # only one member submitted -> cannot generate yet
    assert call("POST", "/trips/{id}/generate", {}, user=creator, id=tid)[0] == 409

    body = prefs_body(culture_museums=0, nightlife=10, beaches=9)
    body["freeText"] = "I want a beach day but no museums"
    status, saved = call("POST", "/trips/{id}/preferences", body, user=anna, id=tid)
    assert status == 200 and saved["freeTextParsed"]["avoid"] == ["museums"]

    # Anna is not the creator
    assert call("POST", "/trips/{id}/generate", {}, user=anna, id=tid)[0] == 403

    status, gen = call("POST", "/trips/{id}/generate", {}, user=creator, id=tid)
    assert status == 202 and gen["status"] == "generating"

    status, state = call("GET", "/trips/{id}", user=anna, id=tid)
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


def test_authentication_required(aws):
    # Defence in depth: API Gateway already rejects requests without a valid Cognito token,
    # but if a route were ever deployed without the authorizer, the Lambda still fails closed.
    assert call("POST", "/trips", {"destination": "Rome", "startDate": "2026-12-04",
                                   "endDate": "2026-12-05", "creatorName": "A"})[0] == 401
    trip = create_trip()
    tid = trip["tripId"]
    assert call("GET", "/trips/{id}", id=tid)[0] == 401
    assert call("POST", "/trips/{id}/join", {"name": "Eve", "token": trip["inviteToken"]}, id=tid)[0] == 401
    assert call("GET", "/places", query={"tripId": tid})[0] == 401


def test_authorization_rules(aws):
    trip = create_trip()
    tid = trip["tripId"]
    assert call("GET", "/trips/{id}", user=EVE, id=tid)[0] == 403                 # signed in, not a member
    assert call("GET", "/places", user=EVE, query={"tripId": tid})[0] == 403
    assert call("POST", "/trips/{id}/join", {"name": "Eve", "token": "wrong"}, user=EVE, id=tid)[0] == 403
    assert call("GET", "/trips/{id}", user=ALEJANDRA, id="nope")[0] == 404
    other = create_trip("Rome", user=ANNA)
    assert call("GET", "/trips/{id}", user=ANNA, id=tid)[0] == 403                # member of another trip
    assert call("GET", "/trips/{id}", user=ALEJANDRA, id=other["tripId"])[0] == 403


def test_join_is_idempotent_per_cognito_user(aws):
    trip = create_trip()
    tid, token = trip["tripId"], trip["inviteToken"]
    assert call("POST", "/trips/{id}/join", {"name": "Anna", "token": token}, user=ANNA, id=tid)[0] == 201
    # Anna opens the link again, e.g. on her phone after signing in there: same member, no duplicate
    status, again = call("POST", "/trips/{id}/join", {"name": "Anna", "token": token}, user=ANNA, id=tid)
    assert status == 200 and again["memberId"] == ANNA
    # the creator opening her own link is not added twice either
    assert call("POST", "/trips/{id}/join", {"name": "Ale", "token": token}, user=ALEJANDRA, id=tid)[0] == 200
    _, state = call("GET", "/trips/{id}", user=ANNA, id=tid)
    assert [m["memberId"] for m in state["members"]] == [ALEJANDRA, ANNA]
    assert state["me"]["memberId"] == ANNA and state["isCreator"] is False


def test_validation_errors(aws):
    bad = [
        {"destination": "Barcelona", "startDate": "2026-12-05", "endDate": "2026-12-01", "creatorName": "A"},
        {"destination": "Barcelona", "startDate": "2026-12-01", "endDate": "2026-12-20", "creatorName": "A"},
        {"destination": "", "startDate": "2026-12-01", "endDate": "2026-12-02", "creatorName": "A"},
        {"destination": "Rome", "startDate": "tomorrow", "endDate": "2026-12-02", "creatorName": "A"},
    ]
    for body in bad:
        assert call("POST", "/trips", body, user=ALEJANDRA)[0] == 400
    trip = create_trip()
    tid, me = trip["tripId"], trip["memberId"]
    wrong = prefs_body()
    del wrong["interests"]["beaches"]
    assert call("POST", "/trips/{id}/preferences", wrong, user=me, id=tid)[0] == 400
    wrong = prefs_body(food=11)
    assert call("POST", "/trips/{id}/preferences", wrong, user=me, id=tid)[0] == 400
    wrong = prefs_body()
    wrong["pace"] = "fast"
    assert call("POST", "/trips/{id}/preferences", wrong, user=me, id=tid)[0] == 400


def test_generation_failure_is_reported(aws, monkeypatch):
    trip = create_trip()
    tid, creator = trip["tripId"], trip["memberId"]
    _, joined = call("POST", "/trips/{id}/join", {"name": "Anna", "token": trip["inviteToken"]}, user=ANNA, id=tid)
    for m in (creator, joined["memberId"]):
        call("POST", "/trips/{id}/preferences", prefs_body(), user=m, id=tid)

    import backend.worker as worker
    original = worker.score

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "score", broken)
    call("POST", "/trips/{id}/generate", {}, user=creator, id=tid)
    _, state = call("GET", "/trips/{id}", user=creator, id=tid)
    assert state["status"] == "failed" and "boom" in state["error"]
    # the creator can retry after a failure
    monkeypatch.setattr(worker, "score", original)
    assert call("POST", "/trips/{id}/generate", {}, user=creator, id=tid)[0] == 202
    _, state = call("GET", "/trips/{id}", user=creator, id=tid)
    assert state["status"] == "done" and state["error"] is None


def test_unknown_route(aws):
    assert api.handler({"routeKey": "DELETE /everything"})["statusCode"] == 404
