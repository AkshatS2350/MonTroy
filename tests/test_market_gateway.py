import hashlib
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.market_data import Candle, Interval, canonical_json, make_snapshot
from services.market_gateway.main import app, create_app, synthetic_status
from services.market_gateway.providers import CandleRequest, ExchangeCalendar, SyntheticProvider


client = TestClient(app)
QUERY = {
    "instrument_id": "DEMO",
    "exchange": "XNYS",
    "interval": "15m",
    "start": "2026-01-02",
    "end": "2026-01-02",
    "seed": 42,
}


def test_same_seed_gives_identical_http_bytes():
    first = client.get("/snapshots", params=QUERY)
    second = TestClient(create_app(SyntheticProvider())).get("/snapshots", params=QUERY)
    different = client.get("/snapshots", params={**QUERY, "seed": 43})
    assert first.status_code == second.status_code == different.status_code == 200
    assert first.content == second.content
    assert first.json()["candles"]
    assert first.json()["candles"] != different.json()["candles"]


@pytest.mark.parametrize(
    "exchange, zone, currency, start, end, holiday, trading_day, opens, closes, count",
    [
        ("XNYS", "America/New_York", "USD", 1, 4, 1, 2, time(9, 30), time(16), 26),
        ("XNSE", "Asia/Kolkata", "INR", 24, 27, 26, 27, time(9, 15), time(15, 30), 25),
    ],
)
def test_candles_stay_within_exchange_calendar(
    exchange, zone, currency, start, end, holiday, trading_day, opens, closes, count,
):
    candles = SyntheticProvider().candles(CandleRequest(
        "DEMO", exchange, Interval.FIFTEEN_MINUTES, date(2026, 1, start), date(2026, 1, end), 1,
    ))
    assert len(candles) == count
    timestamps = [candle.market_timestamp.astimezone(ZoneInfo(zone)) for candle in candles]
    assert {stamp.date() for stamp in timestamps} == {date(2026, 1, trading_day)}
    assert all(stamp.day != holiday for stamp in timestamps)
    assert timestamps[0].time() == opens
    assert (timestamps[-1] + timedelta(minutes=15)).time() == closes
    assert all(opens <= stamp.time() < closes for stamp in timestamps)
    assert all(candle.currency == currency and candle.exchange_timezone == zone for candle in candles)


def test_configurable_calendar_excludes_bars_that_would_overrun_close():
    calendar = ExchangeCalendar("UTC", "EUR", time(9), time(9, 19), weekdays=frozenset({5}))
    candles = SyntheticProvider({"FIXTURE": calendar}).candles(CandleRequest(
        "DEMO", "FIXTURE", Interval.FIVE_MINUTES, date(2026, 1, 2), date(2026, 1, 3), 1,
    ))
    assert [candle.market_timestamp for candle in candles] == [
        datetime(2026, 1, 3, 9, minute, tzinfo=UTC) for minute in (0, 5, 10)
    ]
    assert all(candle.currency == "EUR" for candle in candles)


def test_ohlc_sanity_and_integer_prices():
    response = client.get("/snapshots", params=QUERY)
    for row in response.json()["candles"]:
        assert row["low"] <= min(row["open"], row["close"])
        assert max(row["open"], row["close"]) <= row["high"]
        assert row["volume"] >= 0 and row["origin"] == "synthetic"
        assert row["price_scale"] == 2
        assert all(type(row[key]) is int for key in ("open", "high", "low", "close", "volume"))
    with pytest.raises(ValidationError):
        Candle(**{**row, "high": row["low"] - 1})
    with pytest.raises(ValidationError):
        Candle(**{**row, "open": float(row["open"])})


def test_checksum_covers_every_candle_and_schema():
    payload = client.get("/snapshots", params=QUERY).json()
    checksum = payload.pop("checksum")
    assert payload["schema_version"] == "1.0"
    assert checksum == hashlib.sha256(canonical_json(payload)).hexdigest()
    candles = tuple(Candle(**row) for row in payload["candles"])
    for index, candle in enumerate(candles):
        modified = Candle(**{**candle.model_dump(), "volume": candle.volume + 1})
        changed = candles[:index] + (modified,) + candles[index + 1:]
        assert make_snapshot(changed, "synthetic", synthetic_status(complete=True)).checksum != checksum


@pytest.mark.parametrize(
    "path, params, code, availability, completeness",
    [
        ("/health", {}, 200, "available", "unknown"),
        ("/capabilities", {}, 200, "available", "complete"),
        ("/snapshots", QUERY, 200, "available", "complete"),
        ("/snapshots", {**QUERY, "start": "2026-01-01", "end": "2026-01-01"}, 200,
         "unavailable", "complete"),
        ("/snapshots", {**QUERY, "exchange": "unsupported"}, 422, "unavailable", "unknown"),
        ("/snapshots", {**QUERY, "end": "2026-02-05"}, 422, "unavailable", "unknown"),
        ("/snapshots", {}, 422, "unavailable", "unknown"),
        ("/missing", {}, 404, "unavailable", "unknown"),
    ],
)
def test_all_gateway_responses_have_independent_status_fields(
    path, params, code, availability, completeness,
):
    response = client.get(path, params=params)
    assert response.status_code == code
    payload = response.json()
    expected = {
        "freshness": "not_applicable", "completeness": completeness,
        "origin": "synthetic", "availability": availability,
    }
    assert {field: payload[field] for field in expected} == expected
