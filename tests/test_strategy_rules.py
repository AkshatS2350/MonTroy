"""Rule contracts reject malformed inputs and preserve existing execution math."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

import pytest

import packages.strategies
from packages.accounting import AccountConfig, AccountView, Balances
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.strategy_interface import Observation, StrategyConfig
from packages.strategy_rules import (
    MAX_SPEC_BYTES, RuleStrategy, parse_strategy_spec, predefined_spec, run_rule_strategy,
)
from packages.strategy_runner import run_strategy


ACCOUNT = AccountConfig("DEMO", "USD", 0, 100)
START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)


def dataset(prices=(3, 2, 1, 2, 3, 4, 3, 2, 1, 2), openings=None, scales=None):
    candles = []
    for i, close in enumerate(prices):
        opening = openings[i] if openings is not None else close
        now = START + timedelta(minutes=i)
        candles.append(Candle(
            instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
            interval="1m", price_scale=scales[i] if scales is not None else 0,
            open=opening, high=max(opening, close), low=min(opening, close), close=close,
            volume=1, market_timestamp=now, retrieved_at=now + timedelta(minutes=1),
            source="fixture", adjustment="unadjusted", origin="synthetic",
        ))
    return make_snapshot(tuple(candles), "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic",
        availability="available" if candles else "unavailable",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=START.date(), end=START.date()),
        provider_id="fixture", calendar_revision="v1")


def spec(operator="gt", left=None, right=None, **changes):
    return dict(schema_version="1.0", kind="rules", instrument_id="DEMO",
                cash_buffer_percent=0, entry=[{
                    "left": left or {"kind": "close"}, "operator": operator,
                    "right": right or {"kind": "constant", "value": 2},
                }]) | changes


@pytest.mark.parametrize("name", ["buy_and_hold", "sma_crossover"])
@pytest.mark.parametrize("buffer", [0, 2, 20])
@pytest.mark.parametrize("openings", [None, [3, 2, 1, 2, 3, 3, 3, 2, 1, 2]])
def test_predefined_json_matches_named_strategy_execution(name, buffer, openings):
    data = dataset(openings=openings)
    template = predefined_spec(name, "DEMO", fast=2, slow=3, cash_buffer_percent=buffer)
    restored = parse_strategy_spec(template.model_dump_json())
    rules = run_rule_strategy(data, restored, account=ACCOUNT)
    named = run_strategy(data, name, StrategyConfig("DEMO", fast=2, slow=3,
                         cash_buffer_percent=buffer), account=ACCOUNT)
    assert rules.replay == named.replay
    # Reason text identifies the rule source; financial actions/timestamps agree.
    assert [(d.action, d.decision_timestamp) for d in rules.decisions] == [
        (d.action, d.decision_timestamp) for d in named.decisions
    ]


@pytest.mark.parametrize("changes", [
    {"schema_version": "2.0"}, {"kind": "python"}, {"instrument_id": " "},
    {"allocation_percent": True}, {"allocation_percent": 101},
    {"allocation_percent": 1.5}, {"cash_buffer_percent": -1},
    {"cash_buffer_percent": "2"}, {"entry": []}, {"code": "print(1)"},
    {"kind": "buy_and_hold"},
])
def test_invalid_specs_rejected_before_execution(changes, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("invalid specification reached runner")
    monkeypatch.setattr("packages.strategy_rules.run_strategy_instance", forbidden)
    with pytest.raises(ValueError):
        run_rule_strategy(dataset(), spec(**changes), account=ACCOUNT)


@pytest.mark.parametrize("condition_changes", [
    {"operator": "execute"}, {"operator": "GT"},
    {"left": {"kind": "future_close"}},
    {"left": {"kind": "close", "offset": 1}},
    {"left": {"kind": "sma", "period": True}},
    {"left": {"kind": "sma", "period": 0}},
    {"left": {"kind": "sma", "period": 10001}},
    {"left": {"kind": "sma", "period": 2.0}},
    {"right": {"kind": "constant", "value": 2.0}},
    {"right": {"kind": "constant", "value": True}},
    {"right": {"kind": "constant", "value": 2, "scale": 10}},
])
def test_invalid_conditions_rejected(condition_changes):
    value = spec()
    value["entry"][0].update(condition_changes)
    with pytest.raises(ValueError):
        parse_strategy_spec(value)


def test_spec_size_condition_count_and_forged_models_rejected():
    with pytest.raises(ValueError, match="65536"):
        parse_strategy_spec(" " * (MAX_SPEC_BYTES + 1))
    value = spec()
    value["entry"] *= 17
    with pytest.raises(ValueError):
        parse_strategy_spec(value)
    forged = predefined_spec("buy_and_hold", "DEMO").model_copy(update={"allocation_percent": True})
    with pytest.raises(ValueError):
        run_rule_strategy(dataset(), forged, account=ACCOUNT)


@pytest.mark.parametrize("operator,expected", [
    ("gt", False), ("gte", True), ("lt", False), ("lte", True), ("eq", True),
])
def test_exact_comparisons_at_equal_scaled_prices(operator, expected):
    run = run_rule_strategy(dataset([20, 20], scales=[1, 1]),
                            spec(operator), account=ACCOUNT)
    assert run.decisions[0].action == ("BUY" if expected else "HOLD")


def test_all_conditions_must_match_and_exit_closes_position():
    value = spec("gte")
    value["entry"].append({"left": {"kind": "close"}, "operator": "lt",
                            "right": {"kind": "constant", "value": 3}})
    value["exit"] = [{"left": {"kind": "close"}, "operator": "lt",
                      "right": {"kind": "constant", "value": 2}}]
    run = run_rule_strategy(dataset([3, 2, 2, 1, 1]), json.dumps(value), account=ACCOUNT)
    assert [d.action for d in run.decisions] == ["HOLD", "BUY", "HOLD", "SELL", "HOLD"]
    assert [(f.order.side, f.order.quantity, f.price) for f in run.replay.fills] == [
        ("buy", 50, 2), ("sell", 50, 1),
    ]
    assert run.replay.state.balances == Balances(50)


@pytest.mark.parametrize("operator,prices,expected", [
    ("crosses_above", [2, 3], ["HOLD", "BUY"]),
    ("crosses_below", [2, 1], ["HOLD", "BUY"]),
    ("crosses_above", [3, 3], ["HOLD", "HOLD"]),
    ("crosses_above", [1, 2], ["HOLD", "HOLD"]),
])
def test_cross_requires_previous_sample_and_strict_current_departure(operator, prices, expected):
    run = run_rule_strategy(dataset(prices), spec(operator), account=ACCOUNT)
    assert [d.action for d in run.decisions] == expected


def test_sma_uses_exact_mixed_scale_values_and_closed_prefix():
    value = spec("eq", left={"kind": "sma", "period": 2})
    data = dataset([2, 20, 200], scales=[0, 1, 2])
    original = run_rule_strategy(data, value, account=ACCOUNT)
    changed = run_rule_strategy(dataset([2, 20, 900], scales=[0, 1, 2]), value, account=ACCOUNT)
    assert original.decisions[:2] == changed.decisions[:2]
    assert [d.action for d in original.decisions] == ["HOLD", "BUY", "HOLD"]


def test_rule_lifecycle_reset_dispose_and_mismatched_configuration():
    strategy = RuleStrategy(parse_strategy_spec(spec()))
    config = strategy.spec.strategy_config()
    with pytest.raises(ValueError, match="configuration"):
        strategy.initialize(StrategyConfig("OTHER"))
    strategy.initialize(config)
    data = dataset()
    state = Observation(START + timedelta(minutes=1), data.candles[:1], AccountView(Balances(100), 100, ()))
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


def test_zero_allocation_and_empty_data_do_not_trade():
    for data, value in [(dataset(), spec(allocation_percent=0)), (dataset([]), spec())]:
        assert not run_rule_strategy(data, value, account=ACCOUNT).replay.fills


@pytest.mark.parametrize("value", ["{", "[]", b"null", 42, None])
def test_invalid_json_and_root_types_rejected(value):
    with pytest.raises(ValueError):
        parse_strategy_spec(value)


def test_rule_level_condition_retries_after_rejection_without_pyramiding():
    run = run_rule_strategy(dataset([3, 4, 3, 3]), spec(), account=ACCOUNT)
    # First close sizes 33; gap to 4 rejects. Next close sizes 25 and fills at 3.
    assert [d.action for d in run.decisions] == ["BUY", "BUY", "HOLD", "HOLD"]
    assert [o.status for o in run.replay.state.outcomes] == ["insufficient_cash", "filled"]
    assert run.replay.state.balances == Balances(25, 25)


def test_predefined_template_validation_and_account_identity():
    with pytest.raises(ValueError, match="Unknown"):
        predefined_spec("unknown", "DEMO")
    with pytest.raises(ValueError, match="fast"):
        predefined_spec("sma_crossover", "DEMO", fast=3, slow=2)
    with pytest.raises(ValueError, match="instruments must match"):
        run_rule_strategy(dataset(), spec(instrument_id="OTHER"), account=ACCOUNT)


def test_documented_example_matches_generated_template():
    example = Path(__file__).resolve().parents[1] / "docs/examples/sma-crossover-v1.json"
    assert parse_strategy_spec(example.read_text(encoding="utf-8")) == predefined_spec("sma_crossover", "DEMO")
