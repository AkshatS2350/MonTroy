"""Independent exact-arithmetic and state-machine verification of the ledger."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from math import ceil, floor

from hypothesis import given, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from packages.accounting import (
    MAX_AMOUNT, AccountConfig, Balances, Order, execution_price, minor_value, settle,
)
from packages.market_data import Candle


START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)


def candle(price, scale=0):
    return Candle(instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
                  interval="1m", price_scale=scale, open=price, high=price, low=price, close=price,
                  volume=1, market_timestamp=START, retrieved_at=START + timedelta(minutes=1),
                  source="fixture", adjustment="unadjusted", origin="synthetic")


portable_amount = st.integers(0, MAX_AMOUNT)
scale = st.integers(0, 9)


@given(quantity=portable_amount, price=portable_amount, quote_scale=scale, exponent=scale)
def test_exact_minor_value_matches_rational_reference(quantity, price, quote_scale, exponent):
    reference = round(Fraction(quantity * price * 10**exponent, 10**quote_scale))
    assert minor_value(quantity, price, quote_scale, exponent) == reference


@given(price=portable_amount, bps=st.integers(0, 10000))
def test_adverse_slippage_matches_rational_reference(price, bps):
    buy = execution_price(price, "buy", bps)
    sell = execution_price(price, "sell", bps)
    assert buy == ceil(Fraction(price * (10000 + bps), 10000))
    assert sell == floor(Fraction(price * (10000 - bps), 10000))
    assert 0 <= sell <= price <= buy


@given(price=st.integers(0, 100000), quantity=st.integers(0, 1000), exponent=scale,
       quote_scale=st.integers(0, 8))
def test_equivalent_quote_rescaling_preserves_minor_value(price, quantity, exponent, quote_scale):
    assert minor_value(quantity, price, quote_scale, exponent) == minor_value(
        quantity, price * 10, quote_scale + 1, exponent)


class LedgerMachine(RuleBasedStateMachine):
    @initialize(starting_cash=st.integers(0, 10000), fee=st.integers(0, 30),
                bps=st.integers(0, 10000))
    def start_account(self, starting_cash, fee, bps):
        self.config = AccountConfig("DEMO", "USD", 0, starting_cash, fee, bps)
        self.actual = Balances(starting_cash)
        self.cash, self.holdings, self.fees = starting_cash, 0, 0
        self.count = 0

    @rule(side=st.sampled_from(["buy", "sell"]), quantity=st.integers(1, 100),
          raw=st.integers(0, 200), quote_scale=st.integers(0, 3))
    def trade(self, side, quantity, raw, quote_scale):
        self.count += 1
        order = Order(f"order-{self.count}", side, quantity)
        before = self.actual
        self.actual, outcome, fill = settle(order, START, candle(raw, quote_scale),
                                            self.actual, self.config)
        direction = 1 if side == "buy" else -1
        quote = Fraction(raw * (10000 + direction * self.config.slippage_bps), 10000)
        adjusted = ceil(quote) if side == "buy" else floor(quote)
        gross = round(Fraction(quantity * adjusted, 10**quote_scale))
        if side == "sell" and quantity > self.holdings:
            expected = "insufficient_holdings"
        elif raw > 0 and gross == 0:
            expected = "below_minor_unit"
        elif self.cash - direction * gross - self.config.fee < 0:
            expected = "insufficient_cash"
        else:
            expected = "filled"
            self.cash -= direction * gross + self.config.fee
            self.holdings += direction * quantity
            self.fees += self.config.fee
        assert outcome.status == expected
        if expected == "filled":
            assert fill is not None
            assert (fill.price, fill.gross, fill.fee) == (adjusted, gross, self.config.fee)
        else:
            assert fill is None and self.actual == before

    @invariant()
    def ledger_reconciles(self):
        assert self.actual == Balances(self.cash, self.holdings, self.fees)
        assert min(self.cash, self.holdings, self.fees) >= 0


TestLedgerStateMachine = LedgerMachine.TestCase
