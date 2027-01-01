"""Generated replay sequences, exact recording parity, and future-data isolation."""

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, strategies as st

from packages.accounting import AccountConfig, Balances, Order
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.replay_recording import ReplayRecording, canonical_result, record_replay, replay_recording
from packages.simulation import replay
from packages.strategies import SMACrossover
from packages.strategy_interface import StrategyConfig
from packages.strategy_runner import run_strategy_instance


START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)


def snapshot(prices):
    candles = tuple(Candle(
        instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
        interval="1m", price_scale=0, open=p, high=p, low=p, close=p, volume=1,
        market_timestamp=START + timedelta(minutes=i), retrieved_at=START + timedelta(minutes=i+1),
        source="fixture", adjustment="unadjusted", origin="synthetic",
    ) for i, p in enumerate(prices))
    return make_snapshot(candles, "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic", availability="available",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=START.date(), end=START.date()),
        provider_id="fixture", calendar_revision="v1")


prices = st.lists(st.integers(1, 100), min_size=3, max_size=12)
decision = st.none() | st.tuples(st.sampled_from(["buy", "sell"]), st.integers(0, 20))


@given(steps=st.lists(st.tuples(st.integers(1, 100), decision), min_size=2, max_size=16),
       cash=st.integers(0, 1000), fee=st.integers(0, 10))
def test_replay_reconciles_generated_order_sequence(steps, cash, fee):
    data = snapshot([p for p, _ in steps])
    account = AccountConfig("DEMO", "USD", 0, cash, fee)
    holdings = fees = 0
    pending = None
    outcomes = []
    seen = []

    def decide(now, history, state):
        nonlocal cash, holdings, fees, pending
        i = len(history) - 1
        price, action = steps[i]
        if pending is not None:
            side, quantity = pending
            if side == "sell" and quantity > holdings:
                outcomes.append("insufficient_holdings")
            elif cash - (quantity * price if side == "buy" else -quantity * price) - fee < 0:
                outcomes.append("insufficient_cash")
            else:
                sign = 1 if side == "buy" else -1
                cash -= sign * quantity * price + fee
                holdings += sign * quantity
                fees += fee
                outcomes.append("filled")
        assert state.balances == Balances(cash, holdings, fees)
        assert state.equity == cash + holdings * price
        assert [o.status for o in state.outcomes] == outcomes
        seen.append(now)
        pending = action if action and action[1] > 0 else None
        if action and action[1] == 0:
            outcomes.append("invalid_quantity")
        return Order(f"order-{i}", *action) if action else None

    result = replay(data, decide, account=account)
    if pending is not None:
        outcomes.append("expired")
    assert len(seen) == len(steps)
    assert result.state.balances == Balances(cash, holdings, fees)
    assert [o.status for o in result.state.outcomes] == outcomes


@given(prefix=prices, suffix_a=prices, suffix_b=prices)
def test_future_prices_cannot_change_past_sma_decisions(prefix, suffix_a, suffix_b):
    config = StrategyConfig("DEMO", fast=2, slow=3)
    account = AccountConfig("DEMO", "USD", 0, 10000)
    left = run_strategy_instance(snapshot(prefix + suffix_a), SMACrossover(), config, account=account)
    right = run_strategy_instance(snapshot(prefix + suffix_b), SMACrossover(), config, account=account)
    assert left.decisions[:len(prefix)] == right.decisions[:len(prefix)]
    cutoff = START + timedelta(minutes=len(prefix)-1)
    assert [f for f in left.replay.fills if f.timestamp <= cutoff] == [
        f for f in right.replay.fills if f.timestamp <= cutoff]


@given(prices=prices, fee=st.integers(0, 10), bps=st.integers(0, 1000))
def test_generated_recordings_are_deterministic_and_bound_to_snapshot(prices, fee, bps):
    data = snapshot(prices)
    account = AccountConfig("DEMO", "USD", 0, 10000, fee, bps)

    def decide(now, history, state):
        i = len(history)
        return Order(f"order-{i}", "buy" if i % 2 else "sell", 1)

    first = record_replay(data, decide, account=account)
    second = record_replay(data, decide, account=account)
    assert first.model_dump_json() == second.model_dump_json()
    restored = ReplayRecording.model_validate_json(first.model_dump_json())
    assert canonical_result(replay_recording(data, restored)) == first.result_json.encode()
    changed = snapshot([*prices[:-1], prices[-1]+1])
    with pytest.raises(ValueError, match="checksum mismatch"):
        replay_recording(changed, restored)


@given(side=st.sampled_from(["buy", "sell"]), opening=st.integers(1, 100),
       up=st.integers(0, 100), down=st.integers(0, 100), stop=st.integers(1, 200))
def test_generated_stop_gap_touch_and_expiry_match_reference(side, opening, up, down, stop):
    base = snapshot([10, 10, opening])
    candidate = Candle.model_validate({**dict(base.candles[-1]),
                                      "high": opening+up, "low": max(0, opening-down)})
    data = make_snapshot((*base.candles[:-1], candidate), base.source,
                         ResponseStatus(freshness=base.freshness, completeness=base.completeness,
                                        origin=base.origin, availability=base.availability),
                         request=base.request, provider_id=base.provider_id,
                         calendar_revision=base.calendar_revision)
    account = AccountConfig("DEMO", "USD", 0, 10000)

    def decide(now, history, state):
        if len(history) == 1:
            return Order("seed", "buy", 1)
        if len(history) == 2:
            return Order("stop", side, 1, stop_price=stop)
        return None

    result = replay(data, decide, account=account)
    gap = opening >= stop if side == "buy" else opening <= stop
    touched = candidate.high >= stop if side == "buy" else candidate.low <= stop
    assert result.fills[0].order.order_id == "seed"
    if gap or touched:
        assert len(result.fills) == 2
        fill = result.fills[1]
        assert fill.order.order_id == "stop"
        assert fill.price == (opening if gap else stop)
        assert fill.timestamp == candidate.market_timestamp + (timedelta(0) if gap else timedelta(minutes=1))
        assert result.state.outcomes[-1].status == "filled"
    else:
        assert len(result.fills) == 1
        assert result.state.outcomes[-1].status == "expired"
