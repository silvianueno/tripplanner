"""Export the REAL travellers' answers from DynamoDB for training (owner: Silvia).

Only the preference vector is exported (interests, pace, budget): no names, e-mails, ids or
free text, so the training file holds no personal data. A Scan is fine here: it is an
offline batch job run by hand before retraining, never part of a user request.

Usage (from the repo root, with AWS credentials, e.g. after `aws login`):
    python -m ml.profiles.export_preferences [--table tripplanner-members] [--region eu-north-1]
-> ml/data/real_preferences.jsonl, then: python -m ml.profiles.train
"""

import argparse
import json
from pathlib import Path

import boto3

OUT = Path(__file__).resolve().parent.parent / "data" / "real_preferences.jsonl"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", default="tripplanner-members")
    ap.add_argument("--region", default="eu-north-1")
    args = ap.parse_args()

    table = boto3.resource("dynamodb", region_name=args.region).Table(args.table)
    rows, kwargs = [], {"ProjectionExpression": "preferencesJson"}
    while True:
        page = table.scan(**kwargs)
        for item in page.get("Items", []):
            if not item.get("preferencesJson"):
                continue
            prefs = json.loads(item["preferencesJson"])
            rows.append({"interests": {k: int(v) for k, v in prefs.get("interests", {}).items()},
                         "pace": prefs.get("pace"), "budget": prefs.get("budget")})
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} real answers -> {OUT}")


if __name__ == "__main__":
    main()
