"""Black-box portfolio acceptance tests. Expected values use independent rational arithmetic."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest

from packages.accounting import AccountConfig, Balances, Order
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.simulation import replay


LIMIT = 2**53 - 1
START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
CONFIG = AccountConfig("DEMO", "USD", 2, 1000, 2)


def snapshot(bars, last_changes=None):
    candles = []
    for i, (opening, close, scale) in enumerate(bars):
        start = START + timedelta(minutes=i)
        fields = dict(
            instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
            interval="1m", price_scale=scale, open=opening, high=max(opening, close),
            low=min(opening, close), close=close, volume=1, market_timestamp=start,
            retrieved_at=start + timedelta(minutes=1), source="fixture",
            adjustment="unadjusted", origin="synthetic",
        )
        if i == len(bars) - 1 and last_changes:
            fields.update(last_changes)
        candles.append(Candle(**fields))
    request = CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                            start=START.date(), end=START.date())
    status = ResponseStatus(freshness="not_applicable", completeness="complete",
                            availability="available" if candles else "unavailable", origin="synthetic")
    return make_snapshot(tuple(candles), "fixture", status, request=request,
                         provider_id="fixture", calendar_revision="v1")


def run(bars, orders, config=CONFIG):
    views = []

    def decide(now, history, state):
        views.append(state)
        return orders[len(history) - 1]

    return replay(snapshot(bars), decide, account=config), views


@pytest.mark.parametrize(("opening", "scale"), [
    pytest.param(LIMIT, 2, id="gross-overflows"),
    pytest.param(1, 3, id="positive-gross-rounds-to-zero"),
])
def test_oversell_rejected_before_gross_checks(opening, scale):
    entry = Order("entry", "buy", 1)
    oversell = Order("oversell", "sell", 2)
    exit_order = Order("exit", "sell", 1)
    bars = [(100, 100, 2), (100, 100, 2), (opening, 100, scale), (100, 100, 2)]
    result, views = run(bars, [entry, oversell, exit_order, None])

    assert result.status == "completed"
    before, after = views[1:3]
    assert before.balances == after.balances == Balances(898, 1, 2)
    assert after.outcomes[:-1] == before.outcomes
    rejection = after.outcomes[-1]
    assert (rejection.order, rejection.timestamp, rejection.status) == (
        oversell, START + timedelta(minutes=2), "insufficient_holdings",
    )
    assert [fill.order for fill in result.fills] == [entry, exit_order]
    assert result.state.balances == Balances(996, 0, 4)


def test_reconcile_every_decision_against_trade_log():
    bars = [(120, 120, 2), (125, 140, 2), (1500, 1400, 3), (140, 140, 2),
            (140, 141, 2), (1, 1, 0)]
    orders = [Order("entry", "buy", 3), Order("oversell", "sell", 4), None,
              Order("exit", "sell", 3), None, Order("last", "buy", 2)]
    result, views = run(bars, orders)
    assert run(bars, orders) == (result, views)
    assert result.status == "completed"
    assert [f.order for f in result.fills] == [orders[0], orders[3]]
    assert [o.status for o in result.state.outcomes] == ["filled", "insufficient_holdings",
                                                         "filled", "expired"]
    assert result.state.balances == Balances(1041, 0, 4)
    assert views[1].equity == 1043
    for i, view in enumerate(views):
        cash, holdings, fees = 1000, 0, 0
        cutoff = START + timedelta(minutes=i + 1)
        for trade in result.fills:
            if trade.timestamp >= cutoff:
                continue
            bar = bars[(trade.timestamp - START) // timedelta(minutes=1)]
            price, _, scale = bar
            assert (trade.price, trade.price_scale, trade.fee) == (price, scale, 2)
            gross = round(Fraction(trade.order.quantity * price * 100, 10**scale))
            assert trade.gross == gross
            sign = 1 if trade.order.side == "buy" else -1
            cash -= sign * gross + 2
            holdings += sign * trade.order.quantity
            fees += 2
        assert view.balances == Balances(cash, holdings, fees)
        _, close, scale = bars[i]
        assert view.equity == cash + round(Fraction(holdings * close * 100, 10**scale))
        assert view.outcomes == tuple(o for o in result.state.outcomes if o.timestamp < cutoff)
    with pytest.raises(FrozenInstanceError):
        views[0].balances.cash = 0


@pytest.mark.parametrize(("price", "quantity", "scale", "cash", "fee", "status", "gross"), [
    (99, 1, 2, 100, 1, "filled", 99),
    (100, 1, 2, 100, 1, "insufficient_cash", None),
    (1005, 1, 3, 1000, 0, "filled", 100),
    (1005, 3, 3, 1000, 0, "filled", 302),
    (12, 1, 0, 1500, 0, "filled", 1200),
    (5, 1, 3, 100, 2, "below_minor_unit", None),
    (0, 1, 3, 100, 2, "filled", 0),
    (LIMIT, 1, 2, LIMIT, 0, "filled", LIMIT),
])
def test_buy_at_open(price, quantity, scale, cash, fee, status, gross):
    config = replace(CONFIG, starting_cash=cash, fee=fee)
    result, _ = run([(99, 99, 2), (price, price, scale)], [Order("entry", "buy", quantity), None], config)
    assert result.state.outcomes[0].status == status
    if gross is None:
        assert not result.fills
        assert result.state.balances == Balances(cash)
    else:
        assert result.fills[0].gross == gross
        assert result.state.balances == Balances(cash - gross - fee, quantity, fee)


@pytest.mark.parametrize(("cash", "price", "scale", "status", "end"), [
    (3, 1, 2, "insufficient_cash", Balances(0, 1, 2)),
    (4, 1, 2, "filled", Balances(0, 0, 4)),
    (4, 5, 3, "below_minor_unit", Balances(1, 1, 2)),
])
def test_sell_below_fee_or_settlement_precision(cash, price, scale, status, end):
    result, views = run([(1, 1, 2), (10, 5, 3), (price, price, scale)],
                        [Order("b", "buy", 1), Order("s", "sell", 1), None],
                        replace(CONFIG, starting_cash=cash))
    assert views[1].equity == cash - 3  # one held unit marks to zero
    assert result.state.outcomes[-1].status == status
    assert result.state.balances == end


@pytest.mark.parametrize("quantity", [0, -1, 0.5, True, LIMIT + 1])
def test_invalid_quantity_consumes_order_at_submission(quantity):
    result, views = run([(1, 1, 2)] * 2, [Order("bad", "buy", quantity), None])
    assert not result.fills
    assert views[1].outcomes[0].status == "invalid_quantity"
    assert views[1].outcomes[0].timestamp == START + timedelta(minutes=1)
    assert views[1].balances == Balances(1000)


def test_rejected_order_does_not_retain_mutable_quantity():
    quantity = [1]
    result, views = run([(1, 1, 2)] * 2, [Order("bad", "buy", quantity), None])
    quantity.append(2)
    outcome = result.state.outcomes[0]
    assert views[1].outcomes == (outcome,)
    assert outcome.order.quantity is None
    assert outcome.status == "invalid_quantity"
    assert not result.fills


@pytest.mark.parametrize("changes", [
    {"instrument_id": "OTHER"}, {"currency": "EUR"}, {"adjustment": "split_adjusted"},
    {"adjustment": "total_return"}, {"high": LIMIT + 1},
])
def test_late_ineligible_bar_rejected_before_strategy(changes):
    data = snapshot([(1, 1, 2)] * 2, changes)
    with pytest.raises(ValueError):
        replay(data, lambda *_: pytest.fail("called before preflight"), account=CONFIG)


@pytest.mark.parametrize("config_changes", [
    {"currency_exponent": -1}, {"currency_exponent": 10}, {"currency_exponent": True},
    {"currency": "usd"}, {"starting_cash": LIMIT + 1}, {"fee": -1},
])
def test_invalid_configuration(config_changes):
    with pytest.raises(ValueError):
        replace(CONFIG, **config_changes)


def test_account_instrument_must_match_request():
    with pytest.raises(ValueError, match="instrument"):
        replay(snapshot([(1, 1, 9)]), lambda *_: pytest.fail("unexpected decision"),
               account=replace(CONFIG, instrument_id="OTHER"))


def test_non_order_callback_return_is_an_interface_error():
    with pytest.raises(ValueError):
        run([(1, 1, 2)] * 2, ["buy", None])


def test_invalid_quantity_consumes_order_id():
    result, _ = run([(1, 1, 2)] * 2, [Order("same", "buy", 0), Order("same", "sell", 1)])
    assert [outcome.status for outcome in result.state.outcomes] == ["invalid_quantity", "duplicate_order_id"]
    assert not result.fills


@pytest.mark.parametrize("phase", ["settlement", "marking"])
def test_overflow_retains_earlier_posting_and_skips_decision(phase):
    bars = [(1, 1, 2), (1, 1, 2), (2, 2, 2)]
    orders = [Order("entry", "buy", 1), Order("exit", "sell", 1) if phase == "settlement" else None]
    result, views = run(bars, orders, replace(CONFIG, starting_cash=LIMIT, fee=0))
    assert result.status == "range_error"
    assert result.error_phase == phase
    assert result.error_time == START + timedelta(minutes=2 if phase == "settlement" else 3)
    assert len(views) == 2
    assert [f.order.order_id for f in result.fills] == ["entry"]
    assert result.state.balances == Balances(LIMIT - 1, 1, 0)
    assert result.state.equity is None
    assert [o.status for o in result.state.outcomes] == (
        ["filled", "range_error"] if phase == "settlement" else ["filled"]
    )


def test_mark_overflow_on_same_candle_as_successful_fill():
    result, views = run([(1, 1, 2), (1, 2, 2)], [Order("entry", "buy", 1)],
                        replace(CONFIG, starting_cash=LIMIT, fee=0))
    assert len(views) == len(result.fills) == 1
    assert (result.status, result.error_phase, result.state.equity) == ("range_error", "marking", None)
    assert result.state.balances == Balances(LIMIT - 1, 1, 0)
    assert result.state.outcomes[0].status == "filled"


@pytest.mark.parametrize(("bars", "orders", "fee", "before"), [
    pytest.param(
        [(0, 0, 2), (LIMIT, LIMIT, 2)], [Order("limit", "buy", 2)],
        0, Balances(LIMIT), id="eligible-gross",
    ),
    pytest.param(
        [(0, 0, 2)] * 3, [Order("entry", "buy", LIMIT), Order("limit", "buy", 1)],
        0, Balances(LIMIT, LIMIT), id="holdings",
    ),
    pytest.param(
        [(0, 0, 2), (0, 0, 2), (1, 1, 2)], [Order("entry", "buy", 1), Order("limit", "sell", 1)],
        (LIMIT + 1) // 2, Balances((LIMIT - 1) // 2, 1, (LIMIT + 1) // 2), id="fees",
    ),
])
def test_individual_settlement_bounds_are_atomic(bars, orders, fee, before):
    result, views = run(bars, orders, replace(CONFIG, starting_cash=LIMIT, fee=fee))
    assert result.status == "range_error" and result.error_phase == "settlement"
    assert result.error_time == START + timedelta(minutes=len(bars) - 1)
    assert len(views) == len(orders)
    assert result.state.equity is None
    assert result.state.balances == views[-1].balances == before
    assert [fill.order for fill in result.fills] == orders[:-1]
    rejection = result.state.outcomes[-1]
    assert (rejection.order, rejection.timestamp, rejection.status) == (
        orders[-1], result.error_time, "range_error",
    )


def test_empty_snapshot_keeps_initial_balance():
    result, views = run([], [])
    assert not views
    assert result.state.balances == Balances(1000)
    assert result.state.equity == 1000

def test_large_exact_intermediate_at_highest_supported_scale():
    result, _ = run([(1, 1, 0), (LIMIT, LIMIT, 9)], [Order("max", "buy", 1), None],
                    replace(CONFIG, currency_exponent=9, starting_cash=LIMIT, fee=0))
    assert result.fills[0].gross == result.state.equity == LIMIT
    assert result.state.balances == Balances(0, 1, 0)


@pytest.mark.parametrize("order_id,side", [("", "buy"), (" ", "sell"), ("id", "hold")])
def test_order_identity_and_side(order_id, side):
    with pytest.raises(ValueError):
        Order(order_id, side, 1)
