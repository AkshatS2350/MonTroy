"""Saved order streams must reproduce independently specified financial results."""

from datetime import UTC, datetime, timedelta
import json

import pytest
from pydantic import ValidationError

from packages.accounting import MAX_AMOUNT, AccountConfig, Balances, Order
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.replay_recording import (
    ReplayRecording, canonical_result, record_replay, replay_recording,
)


ACCOUNT = AccountConfig("DEMO", "USD", 0, 100, 1)


def dataset(prices=(10, 12, 11, 13), completeness="complete"):
    start = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
    candles = tuple(Candle(
        instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
        interval="1m", price_scale=0, open=price, high=price, low=price, close=price,
        volume=1, market_timestamp=start + timedelta(minutes=i),
        retrieved_at=start + timedelta(minutes=i+1), source="fixture",
        adjustment="unadjusted", origin="synthetic",
    ) for i, price in enumerate(prices))
    return make_snapshot(candles, "fixture", ResponseStatus(
        freshness="not_applicable", completeness=completeness, origin="synthetic",
        availability="available" if prices else "unavailable",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=start.date(), end=start.date()),
        provider_id="fixture", calendar_revision="v1")


def recording(data=None):
    orders = iter([Order("entry", "buy", 2), Order("exit", "sell", 2),
                   None, Order("last", "buy", 1)])
    return record_replay(data or dataset(), lambda *_: next(orders), account=ACCOUNT)


def test_json_round_trip_replays_hand_calculated_results():
    data = dataset()
    saved = recording(data)
    restored = ReplayRecording.model_validate_json(saved.model_dump_json())
    result = replay_recording(data, restored)
    assert result.state.balances == Balances(96, 0, 2)
    assert result.state.equity == 96
    assert [(f.order.order_id, f.price, f.gross, f.fee) for f in result.fills] == [
        ("entry", 12, 24, 1), ("exit", 11, 22, 1),
    ]
    assert [o.status for o in result.state.outcomes] == ["filled", "filled", "expired"]
    assert saved.result_json.encode() == canonical_result(result)
    assert restored == saved == recording(data)
    assert json.loads(saved.result_json)["state"]["balances"]["cash"] == 96


@pytest.mark.parametrize("change,match", [
    (lambda r: r.model_copy(update={"steps": r.steps[:-1]}), "missing"),
    (lambda r: r.model_copy(update={"steps": r.steps + r.steps[-1:]}), "unused"),
    (lambda r: r.model_copy(update={"steps": (
        r.steps[0].model_copy(update={"timestamp": r.steps[0].timestamp + timedelta(seconds=1)}),
    ) + r.steps[1:]}), "timestamp"),
    (lambda r: r.model_copy(update={"result_json": "{}"}), "financial result"),
    (lambda r: r.model_copy(update={"steps": (
        r.steps[0].model_copy(update={"order": r.steps[0].order.model_copy(update={"quantity": 1})}),
    ) + r.steps[1:]}), "financial result"),
    (lambda r: r.model_copy(update={"account": r.account.model_copy(update={"starting_cash": 101})}),
     "financial result"),
])
def test_changed_recordings_fail_closed(change, match):
    with pytest.raises(ValueError, match=match):
        replay_recording(dataset(), change(recording()))


def test_wrong_dataset_and_forged_snapshot_rejected_before_strategy():
    with pytest.raises(ValueError, match="checksum mismatch"):
        replay_recording(dataset((10, 12, 11, 14)), recording())
    data = dataset()
    forged = data.model_copy(update={"checksum": "0" * 64})
    def forbidden(*_):
        pytest.fail("invalid snapshot reached strategy")
    with pytest.raises(ValidationError, match="checksum"):
        record_replay(forged, forbidden, account=ACCOUNT)


@pytest.mark.parametrize("field,value", [
    ("engine_version", "replay-99.0"), ("schema_version", "99.0"),
    ("unknown_field", True),
])
def test_unsupported_versions_and_fields_rejected(field, value):
    payload = recording().model_dump(mode="json")
    payload[field] = value
    with pytest.raises(ValidationError):
        ReplayRecording.model_validate(payload)


@pytest.mark.parametrize("quantity", [True, 1.5, "2", None, -1, 101])
def test_invalid_and_unaffordable_orders_preserve_rejection_outcomes(quantity):
    data = dataset((10, 12))
    saved = record_replay(data, lambda now, history, _: (
        Order("entry", "buy", quantity) if len(history) == 1 else None
    ), account=ACCOUNT)
    saved = ReplayRecording.model_validate_json(saved.model_dump_json())
    result = replay_recording(data, saved)
    assert result.state.balances == Balances(100)
    assert result.state.outcomes[0].status == (
        "insufficient_cash" if quantity == 101 else "invalid_quantity"
    )
    assert type(saved.steps[0].order.quantity) is type(quantity)


@pytest.mark.parametrize("prices,completeness,status", [
    ((), "complete", "no_market_data"),
    ((10, 12), "partial", "insufficient_data"),
])
def test_no_decisions_for_unusable_data(prices, completeness, status):
    data = dataset(prices, completeness)
    def forbidden(*_):
        pytest.fail("unusable data reached strategy")
    saved = record_replay(data, forbidden, account=ACCOUNT)
    assert saved.steps == ()
    assert replay_recording(data, saved).status == status


@pytest.mark.parametrize("phase,prices,quantity,steps", [
    ("marking", (1, 1, MAX_AMOUNT), 1, 2),
    ("settlement", (1, 2, 2), MAX_AMOUNT, 1),
])
def test_recording_reproduces_early_range_failure(phase, prices, quantity, steps):
    data = dataset(prices)
    account = AccountConfig("DEMO", "USD", 0, MAX_AMOUNT)
    saved = record_replay(data, lambda now, history, _: (
        Order("entry", "buy", quantity) if len(history) == 1 else None
    ), account=account)
    result = replay_recording(data, saved)
    assert len(saved.steps) == steps
    assert result.status == "range_error"
    assert result.error_phase == phase
    assert result.state.equity is None
