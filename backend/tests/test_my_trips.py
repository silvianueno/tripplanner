"""GET /trips: "My trips" from the members GSI, like Tricount's list of groups (on any device)."""

import itertools

from backend import db
from backend.tests.test_api import ALEJANDRA, ANNA, EVE, call, create_trip, prefs_body


def tick(monkeypatch):
    clock = itertools.count(1_800_000_000)
    monkeypatch.setattr(db, "now", lambda: next(clock))   # distinct joinedAt -> deterministic order


def test_lists_created_and_joined_trips_newest_first(aws, monkeypatch):
    tick(monkeypatch)
    rome = create_trip("Rome", user=ANNA)
    bcn = create_trip("Barcelona", user=ALEJANDRA)
    assert call("POST", "/trips/{id}/join", {"name": "Anna", "token": bcn["inviteToken"]},
                user=ANNA, id=bcn["tripId"])[0] == 201
    assert call("POST", "/trips/{id}/preferences", prefs_body(), user=ANNA, id=bcn["tripId"])[0] == 200

    status, body = call("GET", "/trips", user=ANNA)
    assert status == 200
    assert [t["tripId"] for t in body["trips"]] == [bcn["tripId"], rome["tripId"]]   # last joined first
    joined, created = body["trips"]
    assert joined["destination"] == "Barcelona" and joined["isCreator"] is False and joined["name"] == "Anna"
    assert joined["submitted"] is True and joined["status"] == "collecting"
    assert created["destination"] == "Rome" and created["isCreator"] is True and created["submitted"] is False
    assert {"startDate", "endDate", "joinedAt"} <= created.keys()
    assert all("inviteToken" not in t and "inviteLink" not in t for t in body["trips"])   # no secrets in the list


def test_each_user_only_sees_their_own_trips(aws, monkeypatch):
    tick(monkeypatch)
    create_trip("Rome", user=ANNA)
    bcn = create_trip("Barcelona", user=ALEJANDRA)
    assert [t["tripId"] for t in call("GET", "/trips", user=ALEJANDRA)[1]["trips"]] == [bcn["tripId"]]
    assert call("GET", "/trips", user=EVE) == (200, {"trips": []})       # new user: empty list
    assert call("GET", "/trips")[0] == 401                               # no Cognito token


def test_join_twice_lists_the_trip_once(aws, monkeypatch):
    tick(monkeypatch)
    bcn = create_trip("Barcelona", user=ALEJANDRA)
    for _ in range(2):
        call("POST", "/trips/{id}/join", {"name": "Anna", "token": bcn["inviteToken"]}, user=ANNA, id=bcn["tripId"])
    assert len(call("GET", "/trips", user=ANNA)[1]["trips"]) == 1


def test_get_trips_batches_more_than_100(aws):
    for i in range(105):
        db.put_trip({"tripId": f"t{i:03d}", "destination": "Rome", "startDate": "2026-12-04",
                     "endDate": "2026-12-05", "status": "collecting"})
    found = db.get_trips([f"t{i:03d}" for i in range(105)] + ["missing"])
    assert len(found) == 105 and "missing" not in found
