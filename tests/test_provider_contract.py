"""Contract tests for untrusted market-data provider output."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.accounting import AccountConfig
from packages.market_data import CandleRequest, Interval, Snapshot
from packages.simulation import replay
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


@pytest.mark.parametrize("unfinished_count", [1, 26])
def test_unfinished_bars_are_excluded_from_complete_coverage(unfinished_count):
    class UnfinishedProvider(SyntheticProvider):
        def candles(self, request):
            rows = super().candles(request)
            return tuple(row.model_copy(update={
                "retrieved_at": row.market_timestamp + timedelta(minutes=15, microseconds=-1),
            }) if i < unfinished_count else row for i, row in enumerate(rows))

    response = TestClient(create_app(UnfinishedProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 200
    snapshot = Snapshot.model_validate_json(response.content)
    assert snapshot.completeness == "partial"
    assert response.headers["Cache-Control"] == "no-store"
    assert len(snapshot.candles) == 26 - unfinished_count
    assert snapshot.availability == ("available" if snapshot.candles else "unavailable")
    assert all(row.retrieved_at >= row.market_timestamp + timedelta(minutes=15)
               for row in snapshot.candles)
    if not snapshot.candles:
        assert snapshot.market_timestamp is None and snapshot.retrieved_at is None
    calls = []
    result = replay(snapshot, lambda *args: calls.append(args),
                    account=AccountConfig("DEMO", "USD", 2, 10000))
    assert result.status == "insufficient_data"
    assert not calls and not result.fills


def test_overlapping_schedule_is_rejected_before_candles_are_fetched():
    calls = []

    class OverlapProvider(SyntheticProvider):
        def schedule(self, request):
            schedule = super().schedule(request)
            first = schedule.timestamps[0]
            return replace(schedule, timestamps=(first, first + timedelta(minutes=1)))

        def candles(self, request):
            calls.append(request)
            return super().candles(request)

    response = TestClient(create_app(OverlapProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 502
    assert response.headers["Cache-Control"] == "no-store"
    assert not calls
    assert "candles" not in response.json()


@pytest.mark.parametrize("opening,expected_status", [
    (datetime(2026, 1, 5, 14, 30, tzinfo=UTC), 502),  # after requested date
    (datetime(2026, 1, 2, 2, 0, tzinfo=UTC), 502),  # Jan 1 in New York
    (datetime(2026, 1, 3, 2, 0, tzinfo=UTC), 200),  # Jan 2 in New York
])
def test_provider_candle_dates_use_exchange_local_day(opening, expected_status):
    class DateProvider(SyntheticProvider):
        def schedule(self, request):
            return replace(super().schedule(request), timestamps=(opening,))

    response = TestClient(create_app(DateProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == expected_status
    if expected_status == 502:
        assert response.headers["Cache-Control"] == "no-store"
        assert "candles" not in response.json()
    else:
        assert Snapshot.model_validate_json(response.content).completeness == "complete"


def test_schedule_and_candle_instants_match_across_dst_fallback():
    zone = ZoneInfo("America/New_York")
    # Two adjacent 15-minute intervals straddle the repeated local hour.
    openings = (datetime(2026, 11, 1, 1, 45, tzinfo=zone, fold=0),
                datetime(2026, 11, 1, 1, 0, tzinfo=zone, fold=1))

    class FoldProvider(SyntheticProvider):
        def schedule(self, request):
            return replace(super().schedule(request), timestamps=openings)

        def candles(self, request):
            calendar = self._calendars[request.exchange]
            return tuple(self._candle(request, calendar, stamp.astimezone(UTC), timedelta(minutes=15))
                         for stamp in openings)

    response = TestClient(create_app(FoldProvider())).get("/snapshots", params={
        **QUERY, "start": "2026-11-01", "end": "2026-11-01",
    })
    assert response.status_code == 200
    snapshot = Snapshot.model_validate_json(response.content)
    assert snapshot.completeness == "complete"
    assert tuple(row.market_timestamp for row in snapshot.candles) == tuple(
        stamp.astimezone(UTC) for stamp in openings)


@pytest.mark.parametrize("instrument_id", [" ", "\t\n", "\u00a0"])
def test_whitespace_only_instrument_is_rejected_by_request_and_gateway(instrument_id):
    params = {**QUERY, "instrument_id": instrument_id}
    response = TestClient(create_app(SyntheticProvider())).get("/snapshots", params=params)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    with pytest.raises(ValidationError, match="instrument_id"):
        CandleRequest(**params)


def test_nonblank_instrument_identity_is_preserved():
    params = {**QUERY, "instrument_id": "DEMO CLASS A"}
    response = TestClient(create_app(SyntheticProvider())).get("/snapshots", params=params)
    assert response.status_code == 200
    snapshot = Snapshot.model_validate_json(response.content)
    assert snapshot.request.instrument_id == params["instrument_id"]
    assert all(row.instrument_id == params["instrument_id"] for row in snapshot.candles)
