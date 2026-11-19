"""Run the whole app on your laptop, without AWS (fake AWS in memory with moto).

    pip install -r requirements-dev.txt
    python scripts/local_server.py          # then open http://localhost:8000

* Serves frontend/ and routes /api/* to the same Lambda handler used in AWS.
* Fake Cognito under /local-cognito (scripts/local_cognito.py): sign-up codes are printed here,
  and /api/* requests need its token, like API Gateway's JWT authorizer in AWS (401 otherwise).
* DynamoDB / S3 are simulated in memory (data is lost when you stop it).
* The LLM runs in mock mode (rule-based texts). Places come from the seed files.
* Use two browsers (or a private window) with two accounts to simulate two travellers.
"""

import json
import os
import re
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.update({
    "AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "local", "AWS_SECRET_ACCESS_KEY": "local",
    "TRIPS_TABLE": "tripplanner-trips", "MEMBERS_TABLE": "tripplanner-members",
    "PLACES_TABLE": "tripplanner-places", "ITINERARIES_TABLE": "tripplanner-itineraries",
    "DATALAKE_BUCKET": "tripplanner-datalake-local", "LOCAL_MODE": "1", "LOCAL_ASYNC": "1",
    "LLM_MODE": "mock", "FRONTEND_URL": "",
})

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

from scripts.local_cognito import FakeCognito  # noqa: E402

COGNITO = FakeCognito(print_code=lambda msg: print(msg, flush=True))

ROUTES = [
    ("POST", r"^/trips$", "POST /trips"),
    ("POST", r"^/trips/(?P<id>[\w-]+)/join$", "POST /trips/{id}/join"),
    ("POST", r"^/trips/(?P<id>[\w-]+)/preferences$", "POST /trips/{id}/preferences"),
    ("GET", r"^/places$", "GET /places"),
    ("POST", r"^/trips/(?P<id>[\w-]+)/generate$", "POST /trips/{id}/generate"),
    ("GET", r"^/trips/(?P<id>[\w-]+)$", "GET /trips/{id}"),
]


def create_fake_aws():
    ddb = boto3.client("dynamodb")
    for name, keys in [("tripplanner-trips", [("tripId", "S")]),
                       ("tripplanner-members", [("tripId", "S"), ("memberId", "S")]),
                       ("tripplanner-places", [("destination", "S"), ("placeId", "S")]),
                       ("tripplanner-itineraries", [("tripId", "S"), ("version", "N")])]:
        ddb.create_table(TableName=name, BillingMode="PAY_PER_REQUEST",
                         KeySchema=[{"AttributeName": keys[0][0], "KeyType": "HASH"}]
                         + ([{"AttributeName": keys[1][0], "KeyType": "RANGE"}] if len(keys) > 1 else []),
                         AttributeDefinitions=[{"AttributeName": n, "AttributeType": t} for n, t in keys])
    boto3.client("s3").create_bucket(Bucket=os.environ["DATALAKE_BUCKET"])


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "frontend"), **kwargs)

    def _api(self, method):
        from backend.api import handler
        url = urlparse(self.path)
        path = url.path[len("/api"):] or "/"
        for m, pattern, route_key in ROUTES:
            match = re.match(pattern, path)
            if m == method and match:
                break
        else:
            return self._send(404, {"error": f"No route {method} {path}"})
        claims = COGNITO.verify(self.headers.get("authorization"))
        if claims is None:
            return self._send(401, {"message": "Unauthorized"})   # what API Gateway answers
        length = int(self.headers.get("content-length") or 0)
        event = {
            "routeKey": route_key,
            "pathParameters": match.groupdict() or None,
            "queryStringParameters": {k: v[0] for k, v in parse_qs(url.query).items()} or None,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": self.rfile.read(length).decode("utf-8") if length else None,
            "requestContext": {"authorizer": {"jwt": {"claims": claims}}},
        }
        resp = handler(event)
        self._send(resp["statusCode"], json.loads(resp["body"]))

    def _send(self, status, body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        return super().do_GET()

    def _cognito(self):
        length = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            body = {}
        status, data = COGNITO.handle(self.headers.get("x-amz-target"), body)
        self._send(status, data)

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self._api("POST")
        if self.path.rstrip("/") == "/local-cognito":
            return self._cognito()
        return self._send(404, {"error": "not found"})


def main(port=8000):
    with mock_aws():
        create_fake_aws()
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        print(f"Group Trip Planner running locally on http://localhost:{port}  (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
