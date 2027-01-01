"""SIM-002/004 reference values transcribed from the draft's hand calculations."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction as Q

import pytest

import packages.strategies  # Composition root registers built-ins, not the engine.
from packages.accounting import AccountConfig, AccountView, Balances
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.strategy_interface import (
    Decision, Observation, StrategyConfig, create_strategy, register_strategy,
)
from packages.strategy_runner import run_strategy, run_strategy_instance


START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
PRICES = [3, 2, 1, 2, 3, 4, 3, 2, 1, 2]
ACCOUNT = AccountConfig("DEMO", "USD", 0, 100)
CONFIG = StrategyConfig("DEMO", fast=2, slow=3, cash_buffer_percent=0)


def snapshot(prices=PRICES, openings=None, scales=None):
    candles = []
    for i, close in enumerate(prices):
        opening = openings[i] if openings else close
        now = START + timedelta(minutes=i)
        candles.append(Candle(
            instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
            interval="1m", price_scale=scales[i] if scales else 0, open=opening,
            high=max(opening, close), low=min(opening, close), close=close, volume=1,
            market_timestamp=now, retrieved_at=now + timedelta(minutes=1),
            source="fixture", adjustment="unadjusted", origin="synthetic",
        ))
    return make_snapshot(tuple(candles), "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic",
        availability="available" if candles else "unavailable"),
        request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=START.date(), end=START.date()),
        provider_id="fixture", calendar_revision="v1")


def test_sma_hand_reference_indicators_and_signals():
    strategy = create_strategy("sma_crossover")
    strategy.initialize(CONFIG)
    candles = snapshot().candles
    fast = [None, Q(5, 2), Q(3, 2), Q(3, 2), Q(5, 2), Q(7, 2), Q(7, 2), Q(5, 2), Q(3, 2), Q(3, 2)]
    slow = [None, None, Q(2), Q(5, 3), Q(2), Q(3), Q(10, 3), Q(3), Q(2), Q(5, 3)]
    expected = ["HOLD", "HOLD", "HOLD", "HOLD", "BUY", "HOLD", "HOLD", "SELL", "HOLD", "HOLD"]
    for i in range(10):
        holdings = 33 if 5 <= i <= 7 else 0
        state = AccountView(Balances(1 if holdings else 100, holdings), 100, ())
        strategy.observe(Observation(START + timedelta(minutes=i+1), candles[:i+1], state))
        assert (strategy.fast_value, strategy.slow_value) == (fast[i], slow[i])
        assert strategy.decide().action == expected[i]


def test_buy_and_hold_hand_reference_through_engine():
    run = run_strategy(snapshot(), "buy_and_hold", CONFIG, account=ACCOUNT)
    assert [d.action for d in run.decisions] == ["BUY"] + ["HOLD"] * 9
    assert [(f.order.side, f.order.quantity, f.price, f.gross) for f in run.replay.fills] == [("buy", 33, 2, 66)]
    assert run.replay.state.balances == Balances(34, 33, 0)
    assert run.replay.state.equity == 100
    assert run.replay.fills[0].timestamp == snapshot().candles[1].market_timestamp


def test_sma_hand_reference_through_engine_and_gap_rejection():
    run = run_strategy(snapshot(), "sma_crossover", CONFIG, account=ACCOUNT)
    assert [d.action for d in run.decisions] == ["HOLD"] * 4 + ["BUY"] + ["HOLD"] * 5
    assert not run.replay.fills
    assert run.replay.state.outcomes[0].status == "insufficient_cash"
    assert run.replay.state.balances == Balances(100)
    openings = [3, 2, 1, 2, 3, 3, 3, 2, 1, 2]
    run = run_strategy(snapshot(openings=openings), "sma_crossover", CONFIG, account=ACCOUNT)
    assert [d.action for d in run.decisions] == ["HOLD"] * 4 + ["BUY", "HOLD", "HOLD", "SELL", "HOLD", "HOLD"]
    assert [(f.order.side, f.order.quantity, f.price) for f in run.replay.fills] == [("buy", 33, 3), ("sell", 33, 1)]
    assert run.replay.state.balances == Balances(34)


@pytest.mark.parametrize("name", ["buy_and_hold", "sma_crossover"])
def test_identical_inputs_produce_identical_decisions(name):
    assert run_strategy(snapshot(), name, CONFIG, account=ACCOUNT) == run_strategy(snapshot(), name, CONFIG, account=ACCOUNT)


@pytest.mark.parametrize("name", ["buy_and_hold", "sma_crossover"])
def test_future_candles_cannot_change_prior_decisions(name):
    original = run_strategy(snapshot(), name, CONFIG, account=ACCOUNT)
    changed = run_strategy(snapshot(PRICES[:5] + [90, 80, 70, 60, 50]), name, CONFIG, account=ACCOUNT)
    assert original.decisions[:5] == changed.decisions[:5]


def test_invalid_decision_disposes_strategy():
    disposed = []

    class Invalid:
        def initialize(self, config):
            pass

        def observe(self, state):
            pass

        def decide(self):
            return "BUY"

        def reset(self):
            pass

        def dispose(self):
            disposed.append(True)

    register_strategy("invalid_decision_probe", Invalid)
    with pytest.raises(ValueError, match="Invalid strategy decision"):
        run_strategy(snapshot(), "invalid_decision_probe", CONFIG, account=ACCOUNT)
    assert disposed == [True]


@pytest.mark.parametrize("cap,allocation,valid", [
    (0, 1, False), (10, 11, False), (10, 100, False),
    (0, 0, True), (10, 5, True), (10, 10, True),
])
def test_custom_strategy_decision_cannot_exceed_configured_allocation(cap, allocation, valid):
    class AllocationProbe:
        disposed = False

        def initialize(self, config):
            self.config = config

        def observe(self, state):
            self.state = state

        def decide(self):
            return Decision("BUY", self.config.instrument_id, allocation,
                            "allocation probe", self.state.decision_timestamp)

        def dispose(self):
            self.disposed = True

    strategy = AllocationProbe()
    config = StrategyConfig("DEMO", allocation_percent=cap, cash_buffer_percent=0)
    if valid:
        run = run_strategy_instance(snapshot([1, 1]), strategy, config, account=ACCOUNT)
        assert run.decisions[0].allocation_percent == allocation
        assert sum(fill.gross for fill in run.replay.fills) == allocation
    else:
        with pytest.raises(ValueError, match="Invalid strategy decision"):
            run_strategy_instance(snapshot([1, 1]), strategy, config, account=ACCOUNT)
    assert strategy.disposed


def test_registered_interface_cannot_see_next_candle_and_is_disposed():
    retained = []
    lifecycle = []

    class Probe:
        def initialize(self, config):
            lifecycle.append("initialize")

        def observe(self, state):
            index = len(retained)
            assert len(state.history) == index + 1
            assert state.history == snapshot().candles[:index+1]
            with pytest.raises(IndexError):
                state.history[index+1]
            assert not hasattr(state, "snapshot")
            with pytest.raises((AttributeError, TypeError)):
                state.history += (state.history[-1],)
            retained.append(state.history)
            self.state = state

        def decide(self):
            return Decision("HOLD", "DEMO", 100, "probe", self.state.decision_timestamp)

        def reset(self):
            lifecycle.append("reset")

        def dispose(self):
            lifecycle.append("dispose")

    register_strategy("closed_prefix_probe", Probe)
    run_strategy(snapshot(), "closed_prefix_probe", CONFIG, account=ACCOUNT)
    assert [len(h) for h in retained] == list(range(1, 11))
    assert lifecycle == ["initialize", "dispose"]


@pytest.mark.parametrize("changes", [
    {"fast": -1}, {"slow": 0}, {"fast": 30}, {"fast": 31},
    {"fast": True}, {"slow": 3.5}, {"allocation_percent": -1},
    {"allocation_percent": 101}, {"allocation_percent": 2.5},
    {"allocation_percent": True}, {"instrument_id": " "},
])
def test_invalid_strategy_config_rejected(changes):
    with pytest.raises(ValueError, match="instrument_id|allocation_percent|fast|slow"):
        StrategyConfig(**({"instrument_id": "DEMO"} | changes))


def test_flat_equality_and_warm_up():
    run = run_strategy(snapshot([2]*35), "sma_crossover", StrategyConfig("DEMO"), account=ACCOUNT)
    assert all(d.action == "HOLD" for d in run.decisions)
    assert all(d.reason == "warm_up" for d in run.decisions[:30])
    run = run_strategy(snapshot([2, 2, 2, 3, 2, 1]), "sma_crossover", CONFIG, account=ACCOUNT)
    assert [d.action for d in run.decisions] == ["HOLD", "HOLD", "HOLD", "BUY", "HOLD", "SELL"]
    assert run.replay.expired_orders == 1


@pytest.mark.parametrize("name", ["buy_and_hold", "sma_crossover"])
def test_reset_dispose_and_reinitialize(name):
    strategy = create_strategy(name)
    strategy.initialize(CONFIG)
    state = Observation(START + timedelta(minutes=1), snapshot().candles[:1], AccountView(Balances(100), 100, ()))
    strategy.observe(state)
    first = strategy.decide()
    strategy.reset()
    with pytest.raises(ValueError, match="observe"):
        strategy.decide()
    strategy.observe(state)
    assert strategy.decide() == first
    strategy.dispose()
    with pytest.raises(ValueError, match="initialized"):
        strategy.observe(state)
    strategy.initialize(CONFIG)
    strategy.observe(state)
    assert strategy.decide() == first


def test_zero_allocation_zero_price_and_empty_input():
    for data, config in [(snapshot(), StrategyConfig("DEMO", 0)), (snapshot([0, 0]), CONFIG), (snapshot([]), CONFIG)]:
        run = run_strategy(data, "buy_and_hold", config, account=ACCOUNT)
        assert not run.replay.fills
    one = run_strategy(snapshot([3]), "buy_and_hold", CONFIG, account=ACCOUNT)
    assert one.replay.expired_orders == 1


def test_scaled_prices_compare_exactly():
    run = run_strategy(snapshot([2, 20, 200, 20], scales=[0, 1, 2, 1]), "sma_crossover", CONFIG, account=ACCOUNT)
    assert all(d.action == "HOLD" for d in run.decisions)


def test_fee_included_in_percent_budget():
    account = AccountConfig("DEMO", "USD", 0, 100, 2)
    run = run_strategy(snapshot([3, 3]), "buy_and_hold", StrategyConfig("DEMO", 50, cash_buffer_percent=0), account=account)
    assert run.replay.fills[0].order.quantity == 16  # 16*3 + 2 = 50
    assert run.replay.state.balances == Balances(50, 16, 2)


@pytest.mark.parametrize("buffer", [-1, 21, 1.5, True, "2", None])
def test_invalid_cash_buffer_rejected(buffer):
    with pytest.raises(ValueError, match="cash_buffer_percent must be an integer from 0 to 20"):
        StrategyConfig("DEMO", cash_buffer_percent=buffer)


@pytest.mark.parametrize("name", ["buy_and_hold", "sma_crossover"])
@pytest.mark.parametrize("gap_open,buffer,quantity,status", [
    (10201, None, 97, "filled"),  # Default 2% reserve absorbs a 1% gap from 10100.
    (10605, None, 97, "insufficient_cash"),  # 5% gap exhausts actual cash.
    (10201, 0, 99, "insufficient_cash"),  # Explicit zero restores original sizing.
    (10605, 20, 79, "filled"),  # Upper boundary is supported.
])
def test_cash_buffer_gap_fill_and_recorded_rejection(name, gap_open, buffer, quantity, status):
    prices = [10100, 10100] if name == "buy_and_hold" else [10000, 10000, 10000, 10000, 10100, 10100]
    openings = prices.copy()
    openings[-1] = gap_open
    config = StrategyConfig("DEMO", fast=2, slow=3,
                            **({} if buffer is None else {"cash_buffer_percent": buffer}))
    account = AccountConfig("DEMO", "USD", 2, 1_000_000)
    data = snapshot(prices, openings=openings, scales=[2]*len(prices))
    run = run_strategy(data, name, config, account=account)
    outcome, = run.replay.state.outcomes
    assert outcome.order.quantity == quantity
    assert outcome.timestamp == data.candles[-1].market_timestamp
    assert outcome.status == status
    if status == "filled":
        fill, = run.replay.fills
        assert fill.price == gap_open
        assert fill.gross == quantity * gap_open
        assert run.replay.state.balances == Balances(1_000_000 - quantity * gap_open, quantity)
    else:
        assert not run.replay.fills
        assert run.replay.state.balances == Balances(1_000_000)


@pytest.mark.parametrize("stage", ["initialize", "observe", "decide"])
def test_failed_strategy_lifecycle_always_disposes(stage):
    lifecycle = []

    class Failing:
        def initialize(self, config):
            lifecycle.append("initialize")
            if stage == "initialize":
                raise RuntimeError("initialization failed")

        def observe(self, state):
            lifecycle.append("observe")
            if stage == "observe":
                raise RuntimeError("observation failed")

        def decide(self):
            lifecycle.append("decide")
            raise RuntimeError("decision failed")

        def reset(self):
            pass

        def dispose(self):
            lifecycle.append("dispose")

    name = f"failure_cleanup_{stage}"
    register_strategy(name, Failing)
    with pytest.raises(RuntimeError, match="failed"):
        run_strategy(snapshot(), name, CONFIG, account=ACCOUNT)
    expected = ["initialize", "observe", "decide"]
    assert lifecycle == expected[:expected.index(stage) + 1] + ["dispose"]


@pytest.mark.parametrize("allocation,buffer,fee,quantity,cash", [
    (50, 2, 2, 15, 53),  # floor(50 * .98)=49; 15*3 + 2=47.
    (50, 20, 2, 12, 62),  # Budget 40 includes the fee; 13 units cost 41.
    (1, 20, 0, 0, 100),  # Reserve floors the one-unit budget to zero.
    (100, 2, 99, 0, 100),  # Fee alone exceeds the buffered budget.
])
def test_cash_buffer_allocation_and_fee_budget(allocation, buffer, fee, quantity, cash):
    config = StrategyConfig("DEMO", allocation, cash_buffer_percent=buffer)
    account = AccountConfig("DEMO", "USD", 0, 100, fee)
    run = run_strategy(snapshot([3, 3]), "buy_and_hold", config, account=account)
    assert run.replay.state.balances == Balances(cash, quantity, fee if quantity else 0)
    assert len(run.replay.fills) == int(quantity > 0)
    if quantity:
        assert run.replay.fills[0].order.quantity == quantity
