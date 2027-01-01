"""Independent execution-cost vectors through settlement, strategies and playback."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json

import pytest

import packages.strategies
from packages.accounting import MAX_AMOUNT, AccountConfig, Balances, Order
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.replay_recording import ReplayRecording, record_replay, replay_recording
from packages.simulation import replay
from packages.strategy_interface import StrategyConfig
from packages.strategy_rules import predefined_spec, run_rule_strategy
from packages.strategy_runner import run_strategy


ACCOUNT = AccountConfig("DEMO", "USD", 2, 10_000, 2, 25)


def dataset(prices=(1000, 1000, 1100), *, scale=2, openings=None):
    start = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
    candles = []
    for i, price in enumerate(prices):
        opening = openings[i] if openings is not None else price
        now = start + timedelta(minutes=i)
        candles.append(Candle(
            instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
            interval="1m", price_scale=scale, open=opening, high=max(price, opening),
            low=min(price, opening), close=price, volume=1, market_timestamp=now,
            retrieved_at=now + timedelta(minutes=1), source="fixture",
            adjustment="unadjusted", origin="synthetic",
        ))
    return make_snapshot(tuple(candles), "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic", availability="available",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=start.date(), end=start.date()),
        provider_id="fixture", calendar_revision="v1")


def trade_sequence(now, history, state):
    return {1: Order("entry", "buy", 2), 2: Order("exit", "sell", 2)}.get(len(history))


def test_slippage_and_fees_hand_calculated_at_every_close():
    seen = []
    def decide(now, history, state):
        seen.append(state)
        return trade_sequence(now, history, state)
    result = replay(dataset(), decide, account=ACCOUNT)
    assert [s.balances for s in seen] == [Balances(10000), Balances(7992, 2, 2), Balances(10184, 0, 4)]
    assert [s.equity for s in seen] == [10000, 9992, 10184]
    assert [(f.price, f.gross, f.fee) for f in result.fills] == [(1003, 2006, 2), (1097, 2194, 2)]
    assert result.state.balances == Balances(10184, 0, 4)
    assert result.fills[0].timestamp == dataset().candles[1].market_timestamp


@pytest.mark.parametrize("price,bps,buy,sell", [
    (1001, 0, 1001, 1001),
    (1001, 1, 1002, 1000),
    (1000, 100, 1010, 990),
    (0, 10000, 0, 0),
])
def test_adverse_quote_rounding_through_both_sides(price, bps, buy, sell):
    account = AccountConfig("DEMO", "USD", 2, 10000, 0, bps)
    result = replay(dataset([price]*3), trade_sequence, account=account)
    assert [f.price for f in result.fills] == [buy, sell]
    assert result.state.balances == Balances(10000 - 2*buy + 2*sell)


@pytest.mark.parametrize("bps", [-1, 10001, True, 1.5, "25", None])
def test_invalid_slippage_configuration_rejected(bps):
    with pytest.raises(ValueError, match="slippage_bps"):
        replace(ACCOUNT, slippage_bps=bps)


def test_slippage_can_reject_fixed_quantity_without_charging_fee():
    account = replace(ACCOUNT, starting_cash=2002, slippage_bps=100)
    result = replay(dataset([1000, 1000]), lambda now, history, _: (
        Order("entry", "buy", 2) if len(history) == 1 else None
    ), account=account)
    assert result.state.outcomes[0].status == "insufficient_cash"
    assert result.state.balances == Balances(2002)
    assert not result.fills


@pytest.mark.parametrize("name", ["buy_and_hold", "sma_crossover"])
def test_named_and_json_strategy_size_with_known_slippage(name):
    data = dataset([1000, 1000, 1000, 1010, 1010])
    account = replace(ACCOUNT, fee=0, slippage_bps=100)
    config = StrategyConfig("DEMO", fast=2, slow=3, cash_buffer_percent=0)
    named = run_strategy(data, name, config, account=account)
    rules = run_rule_strategy(data, predefined_spec(name, "DEMO", fast=2, slow=3,
                              cash_buffer_percent=0), account=account)
    assert named.replay == rules.replay
    fill, = named.replay.fills
    assert fill.order.quantity == 9
    assert fill.price == (1010 if name == "buy_and_hold" else 1021)
    assert named.replay.state.balances.cash == 10000 - 9*fill.price


def test_adverse_price_overflow_is_atomic():
    account = AccountConfig("DEMO", "USD", 0, MAX_AMOUNT, 0, 1)
    result = replay(dataset([1, MAX_AMOUNT], scale=0), lambda *_: Order("entry", "buy", 1), account=account)
    assert result.status == "range_error"
    assert result.error_phase == "settlement"
    assert result.state.outcomes[0].status == "range_error"
    assert result.state.balances == Balances(MAX_AMOUNT)
    assert not result.fills


def test_oversell_precedes_slipped_gross_overflow():
    account = AccountConfig("DEMO", "USD", 0, MAX_AMOUNT, 0, 1)
    result = replay(dataset([1, MAX_AMOUNT], scale=0), lambda now, history, _: (
        Order("exit", "sell", 2) if len(history) == 1 else None
    ), account=account)
    assert result.state.outcomes[0].status == "insufficient_holdings"
    assert result.state.balances == Balances(MAX_AMOUNT)


def test_full_sell_slippage_rejects_positive_price_rounding_to_zero():
    result = replay(dataset([1000]*3), trade_sequence, account=replace(ACCOUNT, slippage_bps=10000))
    assert [o.status for o in result.state.outcomes] == ["filled", "below_minor_unit"]
    assert result.state.balances == Balances(5998, 2, 2)


def test_new_recording_pins_cost_model_and_replays_json_round_trip():
    data = dataset()
    saved = record_replay(data, trade_sequence, account=ACCOUNT)
    assert saved.schema_version == "1.2"
    assert saved.engine_version == "replay-1.2"
    restored = ReplayRecording.model_validate_json(saved.model_dump_json())
    assert restored.account.slippage_bps == 25
    assert replay_recording(data, restored).state.balances == Balances(10184, 0, 4)
    changed = restored.model_copy(update={"account": restored.account.model_copy(update={"slippage_bps": 0})})
    with pytest.raises(ValueError, match="financial result"):
        replay_recording(data, changed)


def test_legacy_zero_slippage_recording_still_plays():
    data = dataset()
    saved = record_replay(data, trade_sequence, account=replace(ACCOUNT, slippage_bps=0))
    payload = json.loads(saved.model_dump_json())
    payload.update(schema_version="1.0", engine_version="replay-1.0")
    del payload["account"]["slippage_bps"]
    restored = ReplayRecording.model_validate_json(json.dumps(payload))
    assert replay_recording(data, restored).state.balances == Balances(10196, 0, 4)


@pytest.mark.parametrize("changes", [
    {"schema_version": "1.0"},
    {"engine_version": "replay-1.0"},
    {"schema_version": "1.0", "engine_version": "replay-1.0"},
])
def test_inconsistent_or_legacy_cost_versions_rejected(changes):
    saved = record_replay(dataset(), trade_sequence, account=ACCOUNT)
    with pytest.raises(ValueError, match="versions|zero slippage"):
        replay_recording(dataset(), saved.model_copy(update=changes))


def test_forged_boolean_cost_cannot_be_coerced_during_recording_validation():
    saved = record_replay(dataset(), trade_sequence, account=ACCOUNT)
    forged = saved.model_copy(update={"account": saved.account.model_copy(update={"slippage_bps": True})})
    with pytest.raises(ValueError):
        replay_recording(dataset(), forged)


def test_quote_slippage_precedes_aggregate_half_even_settlement():
    account = AccountConfig("DEMO", "USD", 2, 1000, 0, 1)
    result = replay(dataset([1001]*3, scale=3), lambda now, history, _: {
        1: Order("entry", "buy", 3), 2: Order("exit", "sell", 3),
    }.get(len(history)), account=account)
    # Buy quote ceil(1001*1.0001)=1002: 3*1002/10=300.6 -> 301.
    # Sell quote floor(1001*.9999)=1000: 3*1000/10=300 exactly.
    assert [(f.price, f.gross) for f in result.fills] == [(1002, 301), (1000, 300)]
    assert result.state.balances == Balances(999)
