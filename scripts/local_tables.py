"""DynamoDB table definitions for the fake AWS (moto) of the tests and of scripts/local_server.py.

Keep in sync with infra/dynamodb.tf: same keys and the same members GSI.
"""

# Same GSI as infra/dynamodb.tf: members by Cognito user, newest first ("My trips").
MEMBERS_GSI = {"IndexName": "byMember",
               "KeySchema": [{"AttributeName": "memberId", "KeyType": "HASH"},
                             {"AttributeName": "joinedAt", "KeyType": "RANGE"}],
               "Projection": {"ProjectionType": "INCLUDE", "NonKeyAttributes": ["name", "isCreator", "submitted"]}}


def table_spec(name, keys):
    """create_table arguments for one of the project tables (used by the tests and local_server.py)."""
    spec = {"TableName": name, "BillingMode": "PAY_PER_REQUEST",
            "KeySchema": [{"AttributeName": keys[0][0], "KeyType": "HASH"}]
            + ([{"AttributeName": keys[1][0], "KeyType": "RANGE"}] if len(keys) > 1 else []),
            "AttributeDefinitions": [{"AttributeName": n, "AttributeType": t} for n, t in keys]}
    if name.endswith("-members"):
        spec["AttributeDefinitions"].append({"AttributeName": "joinedAt", "AttributeType": "N"})
        spec["GlobalSecondaryIndexes"] = [MEMBERS_GSI]
    return spec
