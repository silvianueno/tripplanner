"""SageMaker forecast: optional, never breaks the API (no AWS needed, client is faked)."""

import io
import json

import pytest

from backend import forecast

TRIP = {"tripId": "t1", "destination": "Barcelona", "startDate": "2026-12-01", "endDate": "2026-12-03"}


def member(mid, submitted=True, **interests):
    prefs = {"interests": {c: 5 for c in ["food", "culture_museums", "history_landmarks", "nightlife",
                                         "nature_outdoors", "beaches", "shopping", "local_experience"]},
             "pace": "moderate", "budget": "medium", "swipes": []}
    prefs["interests"].update(interests)
    return {"memberId": mid, "submitted": submitted, "preferencesJson": json.dumps(prefs)}


class FakeRuntime:
    def __init__(self, answer=b"0.42", error=None):
        self.answer, self.error, self.calls = answer, error, []

    def invoke_endpoint(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {"Body": io.BytesIO(self.answer)}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    forecast.reset_clients()
    monkeypatch.setenv("SATISFACTION_ENDPOINT", "tripplanner-satisfaction")
    yield
    forecast._cache.clear()


def use(monkeypatch, fake):
    monkeypatch.setattr(forecast, "_runtime", lambda: fake)
    return fake


def test_disabled_without_endpoint(monkeypatch):
    monkeypatch.delenv("SATISFACTION_ENDPOINT")
    fake = use(monkeypatch, FakeRuntime())
    assert forecast.forecast(TRIP, [member("a"), member("b")], 25) is None
    assert fake.calls == []


def test_needs_two_submitted_members(monkeypatch):
    fake = use(monkeypatch, FakeRuntime())
    assert forecast.forecast(TRIP, [member("a"), member("b", submitted=False)], 25) is None
    assert fake.calls == []


def test_returns_value_and_level_and_sends_42_csv_features(monkeypatch):
    fake = use(monkeypatch, FakeRuntime(b"0.4213"))
    result = forecast.forecast(TRIP, [member("a", food=9), member("b", nightlife=9)], 25)
    assert result == {"minSatisfaction": 0.42, "level": "low"}
    call = fake.calls[0]
    assert call["EndpointName"] == "tripplanner-satisfaction"
    assert call["ContentType"] == "text/csv"
    assert len(call["Body"].split(",")) == 42


def test_caches_same_trip_and_preferences(monkeypatch):
    fake = use(monkeypatch, FakeRuntime(b"0.7"))
    members = [member("a"), member("b")]
    assert forecast.forecast(TRIP, members, 25)["level"] == "high"
    forecast.forecast(TRIP, members, 25)
    assert len(fake.calls) == 1


def test_endpoint_error_returns_none(monkeypatch):
    use(monkeypatch, FakeRuntime(error=TimeoutError("cold start too slow")))
    assert forecast.forecast(TRIP, [member("a"), member("b")], 25) is None


@pytest.mark.parametrize("value,expected", [(0.30, "low"), (0.50, "medium"), (0.65, "high")])
def test_levels(value, expected):
    assert forecast.level(value) == expected
