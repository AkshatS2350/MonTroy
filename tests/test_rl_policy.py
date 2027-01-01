"""AI-012 golden vectors at the encoder, action and execution boundaries."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import struct

import pytest

from packages.accounting import AccountConfig, AccountView, Balances
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.replay_recording import ENGINE_VERSION
from packages.rl_policy import ACTION_ORDER, CONTRACT_VERSION, FEATURE_ORDER, RLStrategy, adapt_action, encode_observation
from packages.strategy_interface import Observation, StrategyConfig
from packages.strategy_runner import run_strategy_instance


START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
GOLDEN = json.loads((Path(__file__).resolve().parents[1] / "docs/examples/rl-observation-actions-v1.json").read_text(
    encoding="utf-8",
))


def candles(rows):
    bars = []
    for i, (opening, high, low, close, scale) in enumerate(rows):
        timestamp = START + timedelta(minutes=i)
        bars.append(Candle(
            instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
            interval="1m", price_scale=scale, open=opening, high=high, low=low, close=close, volume=1,
            market_timestamp=timestamp, retrieved_at=timestamp + timedelta(minutes=1),
            source="fixture", adjustment="unadjusted", origin="synthetic",
        ))
    return tuple(bars)


def dataset(rows):
    return make_snapshot(candles(rows), "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic", availability="available",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=START.date(), end=START.date()),
        provider_id="fixture", calendar_revision="v1")


def test_golden_fixture_identifies_contract_and_order():
    assert GOLDEN["contract_version"] == CONTRACT_VERSION
    assert GOLDEN["engine_version"] == ENGINE_VERSION
    assert tuple(GOLDEN["feature_order"]) == FEATURE_ORDER
    assert tuple(GOLDEN["action_order"]) == ACTION_ORDER


@pytest.mark.parametrize("vector", GOLDEN["observation_vectors"], ids=lambda case: case["id"])
def test_observation_and_action_vectors(vector):
    account = vector["account"]
    history = candles(vector["closed_bars"])
    now = START + timedelta(minutes=len(history))
    observation = Observation(now, history, AccountView(Balances(account["cash"], account["holdings"]),
                                                        account["equity"], ()))
    config = StrategyConfig("DEMO", allocation_percent=vector["allocation_percent"])
    encoded = encode_observation(observation, config)
    expected = vector["expected"]
    assert encoded.ready is expected["ready"]
    assert encoded.features_ppm == (tuple(expected["features_ppm"]) if expected["ready"] else None)
    assert encoded.mask == tuple(expected["mask"])
    if not encoded.ready:
        assert encoded.features_float32 is None
    if vector["id"] == "mixed-price-scales-flat":
        assert struct.pack(">6f", *encoded.features_float32).hex() == "3e4ccccd3e4ccccd3e8000003f8000000000000000000000"
    for action in vector["actions"]:
        decision = adapt_action(observation, config, action["index"])
        assert (decision.action, decision.reason) == (action["action"], action["reason"])
        assert (decision.instrument_id, decision.allocation_percent, decision.decision_timestamp) == (
            "DEMO", config.allocation_percent, now,
        )


@pytest.mark.parametrize("vector", GOLDEN["execution_vectors"], ids=lambda case: case["id"])
def test_execution_reuses_runner_and_ledger(vector):
    # Warm-up never calls the policy, even if the first fixture action was BUY.
    actions = iter(vector["policy_indices_by_close"][1:])
    strategy = RLStrategy(lambda features, mask: next(actions))
    account = AccountConfig("DEMO", "USD", **vector["account"])
    config = StrategyConfig("DEMO", **vector["strategy"])
    run = run_strategy_instance(dataset(vector["bars"]), strategy, config, account=account)
    expected = vector["expected"]
    assert [decision.action for decision in run.decisions] == expected["actions"]
    assert [decision.reason for decision in run.decisions] == ["rl_not_ready"] + ["rl_policy"] * (len(run.decisions) - 1)
    assert [outcome.order.quantity for outcome in run.replay.state.outcomes] == expected["order_quantities"]
    assert [outcome.status for outcome in run.replay.state.outcomes] == expected["outcomes"]
    assert [fill.price for fill in run.replay.fills] == expected["fill_prices"]
    assert run.replay.state.balances == Balances(expected["cash"], expected["holdings"], expected["fees"])
    assert next(actions, None) is None


def test_policy_only_sees_model_inputs_and_future_candles_do_not_change_prefix():
    def policy_inputs(future):
        captured = []

        def policy(features, mask):
            captured.append((features, mask))
            return 0

        rows = [[1000, 1000, 1000, 1000, 2], [1200, 1200, 1200, 1200, 2], future]
        run = run_strategy_instance(dataset(rows), RLStrategy(policy), StrategyConfig("DEMO"),
                                    account=AccountConfig("DEMO", "USD", 2, 10000))
        assert len(captured) == 2
        assert all(d.action == "HOLD" for d in run.decisions)
        return captured

    lower = policy_inputs([1200, 1200, 1200, 1200, 2])
    higher = policy_inputs([1850, 1850, 1850, 1850, 2])
    assert lower[0] == higher[0]
    assert lower[1] != higher[1]
    assert (len(lower[0][0]), lower[0][1]) == (6, (True, True, False))


def timed_buy_policy(features, mask):
    return 1 if len(features) == 6 and mask == (True, True, False) else 0


def test_policy_can_use_the_existing_isolated_worker():
    strategy = RLStrategy(timed_buy_policy, timeout_seconds=5)
    rows = [[1000, 1000, 1000, 1000, 2]] * 2
    run = run_strategy_instance(dataset(rows), strategy, StrategyConfig("DEMO"),
                                account=AccountConfig("DEMO", "USD", 2, 10000))
    assert [d.action for d in run.decisions] == ["HOLD", "BUY"]
    assert run.replay.expired_orders == 1
