"""Shared pytest fixtures: a fake AWS account (moto) with the same tables (and SNS topic) as Terraform."""

import os

import boto3
import pytest
from moto import mock_aws

TABLES = {
    "TRIPS_TABLE": ("tripplanner-trips", [("tripId", "S")]),
    "MEMBERS_TABLE": ("tripplanner-members", [("tripId", "S"), ("memberId", "S")]),
    "PLACES_TABLE": ("tripplanner-places", [("destination", "S"), ("placeId", "S")]),
    "ITINERARIES_TABLE": ("tripplanner-itineraries", [("tripId", "S"), ("version", "N")]),
}


def _reset_all_clients():
    from backend import db, invoke, notify
    from llm import bedrock
    from places import storage
    db.reset_clients()
    notify.reset_client()
    storage.reset_clients()
    bedrock.reset_client()
    invoke._lambda.cache_clear()


@pytest.fixture
def aws(monkeypatch):
    """Fake AWS with DynamoDB tables + data lake bucket + SNS topic. LLM in mock mode, Lambdas run in-process."""
    env = {
        "AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing", "AWS_SESSION_TOKEN": "testing",
        "LLM_MODE": "mock", "LOCAL_MODE": "1", "LOCAL_ASYNC": "0",
        "DATALAKE_BUCKET": "tripplanner-datalake-test", "FRONTEND_URL": "https://example.test",
    }
    for k, (name, _) in TABLES.items():
        env[k] = name
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("OPENTRIPMAP_SECRET_ARN", raising=False)

    with mock_aws():
        _reset_all_clients()
        ddb = boto3.client("dynamodb", region_name="us-east-1")
        for name, keys in TABLES.values():
            ddb.create_table(
                TableName=name,
                KeySchema=[{"AttributeName": keys[0][0], "KeyType": "HASH"}]
                + ([{"AttributeName": keys[1][0], "KeyType": "RANGE"}] if len(keys) > 1 else []),
                AttributeDefinitions=[{"AttributeName": n, "AttributeType": t} for n, t in keys],
                BillingMode="PAY_PER_REQUEST",
            )
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=env["DATALAKE_BUCKET"])
        topic = boto3.client("sns", region_name="us-east-1").create_topic(Name="tripplanner-trip-ready")
        monkeypatch.setenv("TRIP_TOPIC_ARN", topic["TopicArn"])
        yield
        _reset_all_clients()


def pytest_configure(config):
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
