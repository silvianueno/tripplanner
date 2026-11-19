"""Trip complete -> itinerary e-mailed to the travellers with Amazon SNS (moto).

moto cannot send real e-mails, so each traveller's inbox is simulated with an SQS queue
subscribed with the SAME filter policy that notify.subscribe gives to the e-mail subscription.
moto applies SNS filter policies, so this checks who would really receive the message.
"""

import json
import os

import boto3

from backend import db, notify
from backend.tests.test_api import ALEJANDRA, ANNA, EVE, call, create_trip, prefs_body


def inbox(member_id):
    sqs = boto3.client("sqs")
    url = sqs.create_queue(QueueName=f"inbox-{member_id}")["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    boto3.client("sns").subscribe(TopicArn=os.environ["TRIP_TOPIC_ARN"], Protocol="sqs", Endpoint=arn,
                                  Attributes={"FilterPolicy": json.dumps({"memberId": [member_id]})})
    return url


def received(url):
    msgs = boto3.client("sqs").receive_message(QueueUrl=url, MaxNumberOfMessages=10).get("Messages", [])
    for m in msgs:
        boto3.client("sqs").delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
    return [json.loads(m["Body"]) for m in msgs]


def email_subscriptions():
    sns = boto3.client("sns")
    subs = sns.list_subscriptions_by_topic(TopicArn=os.environ["TRIP_TOPIC_ARN"])["Subscriptions"]
    return {s["Endpoint"]: json.loads(sns.get_subscription_attributes(SubscriptionArn=s["SubscriptionArn"])
                                      ["Attributes"]["FilterPolicy"])
            for s in subs if s["Protocol"] == "email"}


def join(trip, user, name):
    return call("POST", "/trips/{id}/join", {"name": name, "token": trip["inviteToken"]}, user=user, id=trip["tripId"])


def test_last_answer_generates_and_emails_the_itinerary_once(aws):
    boxes = {u: inbox(u) for u in (ALEJANDRA, ANNA, EVE)}
    trip = create_trip(group_size=2)
    tid = trip["tripId"]
    assert join(trip, ANNA, "Anna")[0] == 201
    # creating / joining subscribes the Cognito e-mail, filtered by the member's own id
    assert email_subscriptions() == {f"{ALEJANDRA}@example.test": {"memberId": [ALEJANDRA]},
                                     f"{ANNA}@example.test": {"memberId": [ANNA]}}
    # 2 of 2 travellers already: nobody else can join
    status, body = join(trip, EVE, "Eve")
    assert status == 409 and "full" in body["error"]

    assert call("POST", "/trips/{id}/preferences", prefs_body(food=9), user=ALEJANDRA, id=tid)[0] == 200
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)
    assert state["status"] == "collecting" and state["groupSize"] == 2 and state["emailSent"] is False
    assert received(boxes[ALEJANDRA]) == []

    # the LAST answer completes the trip: generation starts by itself (no click) and the e-mail goes out
    assert call("POST", "/trips/{id}/preferences", prefs_body(beaches=9), user=ANNA, id=tid)[0] == 200
    _, state = call("GET", "/trips/{id}", user=ANNA, id=tid)
    assert state["status"] == "done" and state["itinerary"] and state["emailSent"] is True

    for user in (ALEJANDRA, ANNA):
        [msg] = received(boxes[user])
        assert msg["Subject"] == "Your itinerary for Barcelona is ready"
        assert json.loads(msg["MessageAttributes"]["memberId"]["Value"]) == [ALEJANDRA, ANNA]
        body = msg["Message"]
        assert "DAY 1" in body and "DAY 2" in body and f"https://example.test/?trip={tid}" in body
        first_place = state["itinerary"]["days"][0]["items"][0]["placeId"]
        assert state["placeDetails"][first_place]["name"] in body
    assert received(boxes[EVE]) == []                     # not in this trip -> filtered out by SNS

    # regenerating does not e-mail the group again
    assert call("POST", "/trips/{id}/generate", {}, user=ALEJANDRA, id=tid)[0] == 202
    assert received(boxes[ALEJANDRA]) == [] and received(boxes[ANNA]) == []


def test_no_email_until_every_traveller_answered(aws):
    boxes = {u: inbox(u) for u in (ALEJANDRA, ANNA, EVE)}
    trip = create_trip(group_size=3)
    tid = trip["tripId"]
    join(trip, ANNA, "Anna")
    for user in (ALEJANDRA, ANNA):
        call("POST", "/trips/{id}/preferences", prefs_body(), user=user, id=tid)
    # the organiser can still generate early (2 of 3): itinerary yes, e-mail no (trip not complete)
    assert call("POST", "/trips/{id}/generate", {}, user=ALEJANDRA, id=tid)[0] == 202
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)
    assert state["status"] == "done" and state["emailSent"] is False
    assert all(received(b) == [] for b in boxes.values())

    # the third traveller answers later -> complete -> new itinerary with everyone, e-mailed to the 3
    assert join(trip, EVE, "Eve")[0] == 201
    assert call("POST", "/trips/{id}/preferences", prefs_body(), user=EVE, id=tid)[0] == 200
    _, state = call("GET", "/trips/{id}", user=EVE, id=tid)
    assert state["emailSent"] is True and set(state["itinerary"]["memberSatisfaction"]) == {ALEJANDRA, ANNA, EVE}
    assert all(len(received(b)) == 1 for b in boxes.values())


def test_group_size_is_validated(aws):
    base = {"destination": "Rome", "startDate": "2026-12-04", "endDate": "2026-12-05", "creatorName": "A"}
    for bad in (None, 1, 11, "4", 2.5, True):
        body = dict(base, groupSize=bad) if bad is not None else base
        assert call("POST", "/trips", body, user=ALEJANDRA)[0] == 400, bad
    for ok in (2, 10):
        assert call("POST", "/trips", dict(base, groupSize=ok), user=ALEJANDRA)[0] == 201


def test_trips_created_before_group_size_keep_the_old_behaviour(aws):
    trip = create_trip()
    tid = trip["tripId"]
    boto3.resource("dynamodb").Table(os.environ["TRIPS_TABLE"]).update_item(
        Key={"tripId": tid}, UpdateExpression="REMOVE groupSize")
    for user, name in ((ANNA, "Anna"), (EVE, "Eve")):
        assert join(trip, user, name)[0] == 201                         # no size limit
    for user in (ALEJANDRA, ANNA, EVE):
        call("POST", "/trips/{id}/preferences", prefs_body(), user=user, id=tid)
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)
    assert state["status"] == "collecting" and state["groupSize"] is None   # nothing automatic
    assert call("POST", "/trips/{id}/generate", {}, user=ALEJANDRA, id=tid)[0] == 202
    assert db.get_trip(tid).get("notifiedAt") is None


def test_sns_problems_never_block_the_app(aws, monkeypatch):
    def broken(**kwargs):
        raise RuntimeError("SNS down")

    monkeypatch.setattr(notify._sns(), "subscribe", broken)
    monkeypatch.setattr(notify._sns(), "publish", broken)
    trip = create_trip(group_size=2)
    tid = trip["tripId"]
    assert join(trip, ANNA, "Anna")[0] == 201
    for user in (ALEJANDRA, ANNA):
        assert call("POST", "/trips/{id}/preferences", prefs_body(), user=user, id=tid)[0] == 200
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)
    assert state["status"] == "done" and state["itinerary"] and state["emailSent"] is False
