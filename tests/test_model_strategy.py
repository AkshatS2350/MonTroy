"""Model outputs cannot bypass decision validation or the existing ledger."""

from datetime import UTC, datetime, timedelta
from functools import partial
import json
import multiprocessing
from pathlib import Path
from time import monotonic, sleep

import pytest
from hypothesis import given, strategies as st

from packages.accounting import AccountConfig, AccountView, Balances
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.model_strategy import MAX_OUTPUT_BYTES, ModelDecision, ModelStrategy
from packages.strategy_interface import Observation, StrategyConfig
from packages.strategy_runner import run_strategy_instance


START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
CONFIG = StrategyConfig("DEMO", allocation_percent=50, cash_buffer_percent=0)
ACCOUNT = AccountConfig("DEMO", "USD", 0, 100, 1)


def output(state, **changes):
    return dict(action="BUY", instrument_id="DEMO", allocation_percent=50,
                reason="model_signal", decision_timestamp=state.decision_timestamp.isoformat()) | changes


def dataset():
    candles = tuple(Candle(
        instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
        interval="1m", price_scale=0, open=10, high=10, low=10, close=10, volume=1,
        market_timestamp=START + timedelta(minutes=i), retrieved_at=START + timedelta(minutes=i+1),
        source="fixture", adjustment="unadjusted", origin="synthetic",
    ) for i in range(4))
    return make_snapshot(candles, "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic", availability="available",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=START.date(), end=START.date()),
        provider_id="fixture", calendar_revision="v1")


@pytest.mark.parametrize("encode", [lambda v: v, json.dumps, lambda v: json.dumps(v).encode(),
                                    lambda v: ModelDecision.model_validate(v)])
def test_valid_model_decisions_use_shared_sizing_and_settlement(encode):
    def infer(state):
        action = {1: "BUY", 2: "SELL"}.get(len(state.history), "HOLD")
        return encode(output(state, action=action))
    result = run_strategy_instance(dataset(), ModelStrategy(infer), CONFIG, account=ACCOUNT)
    assert [d.action for d in result.decisions] == ["BUY", "SELL", "HOLD", "HOLD"]
    assert [(f.order.side, f.order.quantity, f.gross) for f in result.replay.fills] == [
        ("buy", 4, 40), ("sell", 4, 40),
    ]
    assert result.replay.state.balances == Balances(98, 0, 2)


@pytest.mark.parametrize("changes", [
    {"action": "buy"}, {"action": "SHORT"}, {"instrument_id": "OTHER"},
    {"allocation_percent": True}, {"allocation_percent": 1.5},
    {"allocation_percent": "50"}, {"allocation_percent": -1},
    {"allocation_percent": 51}, {"allocation_percent": 101},
    {"reason": " "}, {"reason": 42}, {"reason": "x"*257},
    {"decision_timestamp": "2026-01-01T00:00:00Z"},
    {"decision_timestamp": "2026-01-02T09:31:00"}, {"quantity": 1000},
])
def test_bad_output_falls_back_to_hold_without_portfolio_changes(changes):
    strategy = ModelStrategy(lambda state: output(state, **changes))
    result = run_strategy_instance(dataset(), strategy, CONFIG, account=ACCOUNT)
    assert all(d.action == "HOLD" and d.reason == "invalid_model_output" for d in result.decisions)
    assert result.replay.state.balances == Balances(100)
    assert not result.replay.fills and not result.replay.state.outcomes
    assert strategy.config is strategy.observation is None


@pytest.mark.parametrize("value", [None, True, 42, [], "{", "[]", b"null", " "*(MAX_OUTPUT_BYTES+1)],
                         ids=["none", "boolean", "integer", "list", "broken-json", "json-list", "json-null", "oversized"])
def test_malformed_roots_and_oversized_json_fail_closed(value):
    result = run_strategy_instance(dataset(), ModelStrategy(lambda _: value), CONFIG, account=ACCOUNT)
    assert all(d.reason == "invalid_model_output" for d in result.decisions)
    assert result.replay.state.balances == Balances(100)


def test_inference_error_is_redacted_and_later_valid_outputs_can_recover():
    def infer(state):
        if len(state.history) == 1:
            raise RuntimeError("private provider diagnostic")
        return output(state)
    result = run_strategy_instance(dataset(), ModelStrategy(infer), CONFIG, account=ACCOUNT)
    assert result.decisions[0].reason == "invalid_model_output"
    assert result.decisions[1].action == "BUY"
    assert len(result.replay.fills) == 1
    assert result.replay.state.balances == Balances(59, 4, 1)


def test_closed_prefix_immutable_observation_and_lifecycle():
    retained = []
    def infer(state):
        assert len(state.history) == len(retained)+1
        assert not hasattr(state, "snapshot")
        with pytest.raises((AttributeError, TypeError)):
            state.history += (state.history[-1],)
        retained.append(state)
        return output(state, action="HOLD")
    strategy = ModelStrategy(infer)
    run_strategy_instance(dataset(), strategy, CONFIG, account=ACCOUNT)
    assert [len(s.history) for s in retained] == [1, 2, 3, 4]
    assert strategy.config is strategy.observation is None
    with pytest.raises(ValueError, match="observe"):
        strategy.decide()
    strategy.initialize(CONFIG)
    state = Observation(START + timedelta(minutes=1), dataset().candles[:1], AccountView(Balances(100), 100, ()))
    strategy.observe(state)
    strategy.reset()
    with pytest.raises(ValueError, match="observe"):
        strategy.decide()


def test_unvalidated_model_copy_cannot_coerce_boolean_allocation():
    def infer(state):
        return ModelDecision.model_validate(output(state)).model_copy(update={"allocation_percent": True})
    run = run_strategy_instance(dataset(), ModelStrategy(infer), CONFIG, account=ACCOUNT)
    assert not run.replay.fills
    assert all(d.reason == "invalid_model_output" for d in run.decisions)


def test_noncallable_provider_rejected():
    with pytest.raises(ValueError, match="callable"):
        ModelStrategy(None)


def infer_with_first_close_stall(state, marker):
    if len(state.history) == 1:
        Path(marker).touch()
        sleep(30)
    return output(state, action="BUY" if len(state.history) <= 2 else "HOLD")


def test_timed_inference_terminates_stalled_worker_and_recovers(tmp_path):
    marker = tmp_path / "worker-started"
    infer = partial(infer_with_first_close_stall, marker=marker)
    children = {child.pid for child in multiprocessing.active_children()}
    start = monotonic()
    result = run_strategy_instance(dataset(), ModelStrategy(infer, timeout_seconds=3), CONFIG, account=ACCOUNT)
    assert marker.exists()
    assert monotonic() - start < 20
    assert {child.pid for child in multiprocessing.active_children()} <= children
    assert [d.action for d in result.decisions] == ["HOLD", "BUY", "HOLD", "HOLD"]
    assert result.decisions[0].reason == "model_inference_timeout"
    assert [f.order.order_id for f in result.replay.fills] == ["strategy-2"]
    assert result.replay.state.balances == Balances(59, 4, 1)


@pytest.mark.parametrize("timeout", [0, -1, True, float("inf"), float("nan"), "1", 86401])
def test_timed_inference_requires_positive_finite_seconds(timeout):
    with pytest.raises(ValueError, match="timeout_seconds"):
        ModelStrategy(output, timeout_seconds=timeout)


def timed_provider_error(state):
    raise RuntimeError("private provider diagnostic")


def test_timed_worker_failure_returns_generic_hold(capfd):
    strategy = ModelStrategy(timed_provider_error, timeout_seconds=5)
    strategy.initialize(CONFIG)
    candle, *_ = dataset().candles
    state = Observation(START + timedelta(minutes=1), (candle,), AccountView(Balances(100), 100, ()))
    strategy.observe(state)
    decision = strategy.decide()
    assert (decision.action, decision.reason) == ("HOLD", "invalid_model_output")
    assert "private provider diagnostic" not in str(capfd.readouterr())


@given(payload=st.binary(max_size=128))
def test_generated_invalid_utf8_output_cannot_submit_order(payload):
    # Prefix deliberately invalid UTF-8, even if the generated suffix is legal JSON.
    result = run_strategy_instance(dataset(), ModelStrategy(lambda _: b"\xff" + payload),
                                   CONFIG, account=ACCOUNT)
    assert all(d.action == "HOLD" and d.reason == "invalid_model_output" for d in result.decisions)
    assert not result.replay.fills and result.replay.state.balances == Balances(100)


@given(value=st.one_of(st.floats(allow_nan=True, allow_infinity=True),
                      st.integers(max_value=-1), st.integers(min_value=51), st.booleans()))
def test_generated_invalid_model_allocations_never_trade(value):
    result = run_strategy_instance(dataset(), ModelStrategy(lambda s: output(s, allocation_percent=value)),
                                   CONFIG, account=ACCOUNT)
    assert all(d.action == "HOLD" for d in result.decisions)
    assert not result.replay.fills and result.replay.state.balances == Balances(100)


@given(failures=st.integers(min_value=1, max_value=3))
def test_model_can_recover_after_consecutive_errors(failures):
    def infer(state):
        if len(state.history) <= failures:
            raise RuntimeError("private provider diagnostic")
        return output(state, action="HOLD", reason="recovered")

    result = run_strategy_instance(dataset(), ModelStrategy(infer), CONFIG, account=ACCOUNT)
    assert [d.reason for d in result.decisions] == ["invalid_model_output"]*failures + ["recovered"]*(4-failures)
    assert result.replay.state.balances == Balances(100) and not result.replay.fills
