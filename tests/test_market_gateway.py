import hashlib
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.market_data import Candle, CandleRequest, Interval, Snapshot, canonical_json, make_snapshot
from services.market_gateway.main import app, create_app, synthetic_status
from services.market_gateway.providers import EXAMPLE_CALENDARS, ExchangeCalendar, SyntheticProvider


client = TestClient(app)
QUERY = {
    "instrument_id": "DEMO",
    "exchange": "XNYS",
    "interval": "15m",
    "start": "2026-01-02",
    "end": "2026-01-02",
    "seed": 42,
}
EMPTY_QUERY = {**QUERY, "start": "2026-01-01", "end": "2026-01-01"}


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
        instrument_id="DEMO", exchange=exchange, interval=Interval.FIFTEEN_MINUTES,
        start=date(2026, 1, start), end=date(2026, 1, end), seed=1,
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
        instrument_id="DEMO", exchange="FIXTURE", interval=Interval.FIVE_MINUTES,
        start=date(2026, 1, 2), end=date(2026, 1, 3), seed=1,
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
    assert payload["schema_version"] == "1.1"
    assert payload["candles"][0]["schema_version"] == "1.0"
    assert checksum == hashlib.sha256(canonical_json(payload)).hexdigest()
    candles = tuple(Candle(**row) for row in payload["candles"])
    for index, candle in enumerate(candles):
        modified = Candle(**{**candle.model_dump(), "volume": candle.volume + 1})
        changed = candles[:index] + (modified,) + candles[index + 1:]
        assert make_snapshot(
            changed, "synthetic", synthetic_status(complete=True),
            request=CandleRequest.model_validate(payload["request"]),
            provider_id=payload["provider_id"], calendar_revision=payload["calendar_revision"],
        ).checksum != checksum


@pytest.mark.parametrize("tampered_field", ["checksum", "candle", "source", "retrieved_at"])
def test_snapshot_rejects_tampering(tampered_field):
    response = client.get("/snapshots", params=QUERY)
    assert response.status_code == 200
    assert Snapshot.model_validate_json(response.content).model_dump(mode="json") == response.json()
    payload = response.json()
    if tampered_field == "candle":
        payload["candles"][0]["volume"] += 1
    else:
        replacement = {
            "checksum": "0" * 64,
            "source": "tampered",
            "retrieved_at": "2026-01-03T00:00:00Z",
        }
        payload[tampered_field] = replacement[tampered_field]
    with pytest.raises(ValidationError, match="snapshot checksum does not match its content"):
        Snapshot.model_validate(payload)


@pytest.mark.parametrize("timezone", ["Mars/Olympus", "../UTC", "/etc/localtime", "localtime"])
def test_candle_rejects_invalid_iana_timezone(timezone):
    row = client.get("/snapshots", params=QUERY).json()["candles"][0]
    assert Candle.model_validate(row).exchange_timezone == "America/New_York"
    with pytest.raises(ValidationError, match="valid IANA timezone identifier"):
        Candle.model_validate({**row, "exchange_timezone": timezone})


@pytest.mark.parametrize(
    "path, params, code, source",
    [
        ("/health", {}, 200, "market_gateway"),
        ("/capabilities", {}, 200, "market_gateway"),
        ("/missing", {}, 404, "market_gateway"),
        ("/snapshots", {}, 422, "market_gateway"),
        ("/snapshots", {**QUERY, "exchange": "invalid"}, 422, "market_gateway"),
    ],
)
def test_responses_without_market_data_have_provenance(path, params, code, source):
    before = datetime.now(UTC)
    response = client.get(path, params=params)
    after = datetime.now(UTC)
    assert response.status_code == code
    payload = response.json()
    assert payload["source"] == source
    assert payload["market_timestamp"] is None
    assert before <= datetime.fromisoformat(payload["retrieved_at"]) <= after


def test_confirmed_empty_is_stable_and_normalizes_default_seed():
    query = {key: value for key, value in EMPTY_QUERY.items() if key != "seed"}
    first = client.get("/snapshots", params=query)
    second_client = TestClient(create_app(SyntheticProvider()))
    second = second_client.get("/snapshots", params={**query, "seed": 0})
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    snapshot = Snapshot.model_validate_json(first.content)
    assert snapshot.request.model_dump(mode="json") == {**query, "seed": 0}
    assert snapshot.provider_id == "equiterm.synthetic"
    assert snapshot.market_timestamp is snapshot.retrieved_at is None
    assert snapshot.candles == ()
    assert snapshot.completeness == "complete" and snapshot.availability == "unavailable"


def test_empty_digest_binds_each_request_field_provider_and_calendar():
    calendars = {
        name: replace(calendar, holidays=frozenset({date(2026, 1, 1), date(2026, 1, 2)}))
        for name, calendar in EXAMPLE_CALENDARS.items()
    }
    fixture_provider = SyntheticProvider(calendars)

    def load(provider, query):
        result = TestClient(create_app(provider)).get("/snapshots", params=query)
        snapshot = Snapshot.model_validate_json(result.content)
        assert snapshot.candles == () and snapshot.completeness == "complete"
        return snapshot

    baseline_query = {**EMPTY_QUERY, "end": "2026-01-02"}
    baseline = load(fixture_provider, baseline_query)
    for field, value in {
        "instrument_id": "OTHER", "exchange": "XNSE", "interval": "5m",
        "start": "2026-01-02", "end": "2026-01-01", "seed": 7,
    }.items():
        assert load(fixture_provider, {**baseline_query, field: value}).checksum != baseline.checksum

    class OtherProvider(SyntheticProvider):
        provider_id = "other.synthetic"

    assert load(OtherProvider(calendars), baseline_query).checksum != baseline.checksum
    calendars["XNYS"] = replace(calendars["XNYS"], closes_at=time(15))
    revised = load(SyntheticProvider(calendars), baseline_query)
    assert revised.calendar_revision != baseline.calendar_revision
    assert revised.checksum != baseline.checksum


@pytest.mark.parametrize(
    "change", [
        {"request": {**EMPTY_QUERY, "seed": 1}},
        {"provider_id": "other.synthetic"},
        {"calendar_revision": "changed"},
        {"completeness": "partial"},
    ],
)
def test_empty_snapshot_rejects_tampered_identity_or_status(change):
    payload = client.get("/snapshots", params=EMPTY_QUERY).json()
    with pytest.raises(ValidationError, match="snapshot checksum does not match its content"):
        Snapshot.model_validate({**payload, **change})


@pytest.mark.parametrize("keep", [0, 1])
def test_missing_scheduled_bars_are_incomplete_and_not_cacheable(keep):
    class MissingBarsProvider(SyntheticProvider):
        def candles(self, request):
            return super().candles(request)[:keep]

    response = TestClient(create_app(MissingBarsProvider())).get("/snapshots", params=QUERY)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    snapshot = Snapshot.model_validate_json(response.content)
    assert snapshot.completeness == "partial"
    assert snapshot.availability == ("available" if keep else "unavailable")
    assert len(snapshot.candles) == keep


def test_provider_failure_has_provenance():
    class BrokenProvider(SyntheticProvider):
        def candles(self, request):
            raise RuntimeError("provider failed")

    broken_client = TestClient(create_app(BrokenProvider()), raise_server_exceptions=False)
    before = datetime.now(UTC)
    response = broken_client.get("/snapshots", params=QUERY)
    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store"
    payload = response.json()
    assert "checksum" not in payload
    assert payload["source"] == "market_gateway"
    assert payload["market_timestamp"] is None
    assert before <= datetime.fromisoformat(payload["retrieved_at"]) <= datetime.now(UTC)


def test_nonempty_snapshot_uses_candle_timestamps():
    payload = client.get("/snapshots", params=QUERY).json()
    assert payload["market_timestamp"] == payload["candles"][-1]["market_timestamp"]
    assert payload["retrieved_at"] == payload["candles"][-1]["retrieved_at"]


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
