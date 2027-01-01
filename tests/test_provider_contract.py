"""Contract tests for untrusted market-data provider output."""

from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from packages.market_data import Interval, Snapshot
from services.market_gateway.main import create_app
from services.market_gateway.providers import SyntheticProvider


QUERY = dict(instrument_id="DEMO", exchange="XNYS", interval="15m",
             start="2026-01-02", end="2026-01-02", seed=42)


def test_versioned_synthetic_snapshot_matches_cross_platform_golden_digest():
    # Snapshot v1.1, bundled tzdata 2026.1, fixture XNYS calendar and seed 42.
    # Deliberate changes to fixture generation/canonicalization require review.
    response = TestClient(create_app(SyntheticProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 200
    snapshot = Snapshot.model_validate_json(response.content)
    assert snapshot.checksum == "79d9d7a0abbfa4ac03586117b676441d32d68345df4257edf4751134ce6f2c3b"
    assert len(snapshot.candles) == 26


@pytest.mark.parametrize("change", [
    {"instrument_id": "WRONG"}, {"exchange": "XNSE"},
    {"interval": Interval.FIVE_MINUTES}, {"origin": "real"},
    {"source": "unadvertised"}, {"adjustment": "total_return"},
    {"currency": "EUR"}, {"exchange_timezone": "UTC"},
    {"price_scale": True}, {"high": 0},
])
def test_rejects_inconsistent_or_invalid_provider_candle(change):
    class BadProvider(SyntheticProvider):
        def candles(self, request):
            rows = super().candles(request)
            return (rows[0].model_copy(update=change), *rows[1:])

    response = TestClient(create_app(BadProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 502
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["availability"] == "unavailable"
    assert "candles" not in response.json()


@pytest.mark.parametrize("mode", ["reversed", "duplicate", "unscheduled", "non_candle"])
def test_rejects_bad_provider_sequence(mode):
    class BadProvider(SyntheticProvider):
        def candles(self, request):
            rows = super().candles(request)
            if mode == "reversed":
                return rows[::-1]
            if mode == "duplicate":
                return (rows[0], *rows)
            if mode == "non_candle":
                return (None, *rows[1:])
            return (rows[0].model_copy(update={
                "market_timestamp": rows[0].market_timestamp - timedelta(minutes=1),
            }), *rows[1:])

    response = TestClient(create_app(BadProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 502
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("mode", ["duplicate", "reversed", "naive"])
def test_rejects_bad_provider_schedule(mode):
    class BadScheduleProvider(SyntheticProvider):
        def schedule(self, request):
            schedule = super().schedule(request)
            rows = schedule.timestamps
            if mode == "duplicate":
                timestamps = (rows[0], *rows)
            elif mode == "reversed":
                timestamps = rows[::-1]
            else:
                timestamps = (rows[0].replace(tzinfo=None), *rows[1:])
            return replace(schedule, timestamps=timestamps)

    response = TestClient(create_app(BadScheduleProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 502
    assert response.headers["Cache-Control"] == "no-store"


def test_ordered_partial_provider_result_is_explicitly_uncacheable():
    class PartialProvider(SyntheticProvider):
        def candles(self, request):
            return super().candles(request)[::2]

    response = TestClient(create_app(PartialProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    snapshot = Snapshot.model_validate_json(response.content)
    assert snapshot.completeness == "partial"
    assert len(snapshot.candles) == 13
