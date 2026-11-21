"""Traveller profiles: K-Means model served by SageMaker, assigned when preferences are saved."""

import io
import json
import tarfile
from pathlib import Path

from backend import profiles
from backend.tests.test_api import ALEJANDRA, ANNA, call, create_trip, prefs_body
from ml.profiles import inference

ROOT = Path(__file__).resolve().parents[2]
MODEL_JSON = ROOT / "ml" / "model" / "profiles.json"
ARTIFACT = ROOT / "ml" / "model" / "profiles.tar.gz"
CATS = inference.CATEGORIES


def lover(category):
    return prefs_body(**{c: (10 if c == category else 2) for c in CATS})


def join_anna(trip):
    assert call("POST", "/trips/{id}/join", {"name": "Anna", "token": trip["inviteToken"]},
                user=ANNA, id=trip["tripId"])[0] == 201


# ------------------------------------------------------------------ the model artifact

def test_artifact_is_what_sagemaker_will_load(tmp_path):
    """profiles.tar.gz = the committed model + the committed serving code (retrain after changing either)."""
    with tarfile.open(ARTIFACT) as tar:
        assert sorted(tar.getnames()) == ["code/inference.py", "profiles.json"]
        tar.extractall(tmp_path, filter="data")
    assert (tmp_path / "profiles.json").read_text() == MODEL_JSON.read_text()
    assert (tmp_path / "code" / "inference.py").read_text() == (ROOT / "ml" / "profiles" / "inference.py").read_text()

    # The SageMaker serving contract, exactly as the scikit-learn container calls it
    model = inference.model_fn(str(tmp_path))
    data = inference.input_fn(json.dumps({"interests": {"beaches": 10}, "pace": "relaxed"}).encode(), "application/json")
    body, content_type = inference.output_fn(inference.predict_fn(data, model), "application/json")
    assert content_type == "application/json"
    assert {"profileId", "name", "emoji", "distance"} <= json.loads(body).keys()


def test_model_is_consistent():
    model = json.loads(MODEL_JSON.read_text())
    assert model["features"] == inference.FEATURES
    assert len(model["mean"]) == len(model["scale"]) == len(inference.FEATURES)
    names = [p["name"] for p in model["profiles"]]
    assert len(names) == len(set(names)) >= 4                       # unique names
    assert all(len(p["centre"]) == len(inference.FEATURES) for p in model["profiles"])
    assert abs(sum(p["share"] for p in model["profiles"]) - 1) < 0.01


def test_clear_tastes_get_the_matching_profile():
    model = json.loads(MODEL_JSON.read_text())
    named = {p["name"].split(" & ")[0] for p in model["profiles"]}
    expected = {"food": "Foodie", "beaches": "Beach lover", "nightlife": "Night owl",
                "culture_museums": "Culture lover", "nature_outdoors": "Nature lover"}
    for category, label in expected.items():
        if label in named:                                          # only labels this training produced
            assert inference.assign(model, lover(category))["name"].startswith(label)


# ------------------------------------------------------------------ through the API

def test_profile_assigned_when_preferences_are_saved(aws, monkeypatch):
    monkeypatch.setenv("PROFILES_LOCAL", "1")
    trip = create_trip()
    tid = trip["tripId"]
    join_anna(trip)
    status, saved = call("POST", "/trips/{id}/preferences", lover("food"), user=ANNA, id=tid)
    assert status == 200 and saved["profile"]["name"]
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)
    by_id = {m["memberId"]: m for m in state["members"]}
    assert by_id[ANNA]["profile"] == saved["profile"]               # every member sees it
    assert by_id[ALEJANDRA]["profile"] is None                      # has not answered yet


def test_feature_off_changes_nothing(aws):
    trip = create_trip()
    status, saved = call("POST", "/trips/{id}/preferences", lover("food"), user=ALEJANDRA, id=trip["tripId"])
    assert status == 200 and saved["profile"] is None
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=trip["tripId"])
    assert state["members"][0]["profile"] is None


class FakeRuntime:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def invoke_endpoint(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise TimeoutError("cold start too slow")
        model = json.loads(MODEL_JSON.read_text())
        result = inference.assign(model, json.loads(kwargs["Body"]))
        return {"Body": io.BytesIO(json.dumps(result).encode())}


def test_endpoint_failure_never_blocks_and_is_retried_later(aws, monkeypatch):
    monkeypatch.setenv("PROFILES_ENDPOINT", "tripplanner-profiles")
    runtime = FakeRuntime(fail=True)
    fake = lambda: runtime  # noqa: E731
    fake.cache_clear = lambda: None                                 # like the real lru_cache client
    monkeypatch.setattr(profiles, "_runtime", fake)
    trip = create_trip()
    tid = trip["tripId"]
    join_anna(trip)
    for user in (ALEJANDRA, ANNA):
        status, saved = call("POST", "/trips/{id}/preferences", lover("beaches"), user=user, id=tid)
        assert status == 200 and saved["profile"] is None           # preferences saved anyway
    sent = json.loads(runtime.calls[0]["Body"])
    assert set(sent) == {"interests", "pace", "budget"}             # no names or free text leave the API

    runtime.fail = False
    calls_before = len(runtime.calls)
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)  # backfills ONE traveller per request
    assert len(runtime.calls) == calls_before + 1
    assert sum(m["profile"] is not None for m in state["members"]) == 1
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)
    assert all(m["profile"] for m in state["members"])
    _, state = call("GET", "/trips/{id}", user=ALEJANDRA, id=tid)  # nothing left to do: no more calls
    assert len(runtime.calls) == calls_before + 2
