"""Settlement and immutable decision records for single-instrument replay."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from packages.market_data import Candle


MAX_AMOUNT = 2**53 - 1


def _bounded(value: int, maximum: int = MAX_AMOUNT) -> bool:
    return type(value) is int and 0 <= value <= maximum


@dataclass(frozen=True)
class AccountConfig:
    instrument_id: str
    currency: str
    currency_exponent: int
    starting_cash: int
    fee: int = 0
    slippage_bps: int = 0
    max_order_quantity: int | None = None
    max_pending_orders: int | None = None
    max_position_units: int | None = None

    def __post_init__(self):
        if not isinstance(self.instrument_id, str) or not self.instrument_id.strip():
            raise ValueError("Expected a nonblank account instrument")
        if not isinstance(self.currency, str) or not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("Expected a three-letter account currency")
        if not _bounded(self.currency_exponent, 9):
            raise ValueError("Unsupported currency exponent")
        if not _bounded(self.starting_cash) or not _bounded(self.fee):
            raise ValueError("Starting cash and fee must be portable nonnegative integers")
        if not _bounded(self.slippage_bps, 10_000):
            raise ValueError("slippage_bps must be an integer from 0 to 10000")
        for name in ("max_order_quantity", "max_pending_orders", "max_position_units"):
            limit = getattr(self, name)
            if limit is not None and not _bounded(limit):
                raise ValueError(f"{name} must be a portable nonnegative integer or None")

    def validate_candle(self, candle: Candle) -> None:
        if (candle.instrument_id, candle.currency) != (self.instrument_id, self.currency):
            raise ValueError("Candle instrument or currency differs from the account")
        if candle.adjustment != "unadjusted" or not _bounded(candle.price_scale, 9):
            raise ValueError("Unsupported candle adjustment or price scale")
        if max(candle.open, candle.high, candle.low, candle.close) > MAX_AMOUNT:
            raise ValueError("OHLC price exceeds the portable bound")


@dataclass(frozen=True)
class Order:
    order_id: str
    side: Literal["buy", "sell"]
    quantity: int | float | bool | str | None
    stop_price: int | None = None
    stop_price_scale: int = 0

    def __post_init__(self):
        if type(self.order_id) is not str or not self.order_id.strip():
            raise ValueError("Expected a nonblank order ID")
        if type(self.side) is not str or self.side not in ("buy", "sell"):
            raise ValueError("Unsupported order side")
        if not _bounded(self.stop_price_scale, 9):
            raise ValueError("stop_price_scale must be an integer from 0 to 9")
        if self.stop_price is not None and not _bounded(self.stop_price):
            raise ValueError("stop_price must be a portable nonnegative integer")
        if self.stop_price is None and self.stop_price_scale != 0:
            raise ValueError("stop_price_scale requires a stop_price")
        # Reject unsupported quantities without retaining caller-owned objects in outcomes.
        if type(self.quantity) not in (int, float, bool, str, type(None)):
            object.__setattr__(self, "quantity", None)

    @property
    def valid_quantity(self) -> bool:
        return _bounded(self.quantity) and self.quantity > 0


@dataclass(frozen=True)
class Balances:
    cash: int
    holdings: int = 0
    fees: int = 0


@dataclass(frozen=True)
class Fill:
    order: Order
    timestamp: datetime
    price: int
    price_scale: int
    gross: int
    fee: int


@dataclass(frozen=True)
class Outcome:
    order: Order
    timestamp: datetime
    status: Literal["filled", "expired", "invalid_quantity", "below_minor_unit",
                  "insufficient_cash", "insufficient_holdings", "range_error",
                  "duplicate_order_id", "order_quantity_limit", "pending_order_limit", "position_limit"]


@dataclass(frozen=True)
class AccountView:
    balances: Balances
    equity: int | None
    outcomes: tuple[Outcome, ...]


def minor_value(quantity: int, price: int, scale: int, exponent: int) -> int:
    denominator = 10**scale
    whole, remainder = divmod(quantity * price * 10**exponent, denominator)
    twice = 2 * remainder
    return whole + int(twice > denominator or (twice == denominator and whole % 2 == 1))


def execution_price(price: int, side: Literal["buy", "sell"], slippage_bps: int) -> int:
    """Validated price/config inputs; adverse rounding at the candle's quote scale.

    The exact intermediate may exceed MAX_AMOUNT; the settlement caller records
    that as a range failure before committing a trade.
    """
    if side == "buy":
        return (price * (10_000 + slippage_bps) + 9_999) // 10_000
    return price * (10_000 - slippage_bps) // 10_000


def settle(order: Order, opening: datetime, candle: Candle, balances: Balances,
           config: AccountConfig, *, reference_quote: tuple[int, int] | None = None,
           ) -> tuple[Balances, Outcome, Fill | None]:
    quantity = order.quantity
    if order.side == "sell" and quantity > balances.holdings:
        return balances, Outcome(order, opening, "insufficient_holdings"), None
    if (order.side == "buy" and config.max_position_units is not None
            and balances.holdings + quantity > config.max_position_units):
        return balances, Outcome(order, opening, "position_limit"), None
    reference_price, scale = reference_quote if reference_quote is not None else (candle.open, candle.price_scale)
    price = execution_price(reference_price, order.side, config.slippage_bps)
    gross = minor_value(quantity, price, scale, config.currency_exponent)
    if price > MAX_AMOUNT or gross > MAX_AMOUNT:
        return balances, Outcome(order, opening, "range_error"), None
    if reference_price > 0 and gross == 0:
        return balances, Outcome(order, opening, "below_minor_unit"), None
    direction = 1 if order.side == "buy" else -1
    holdings = balances.holdings + direction * quantity
    cash = balances.cash - direction * gross - config.fee
    fees = balances.fees + config.fee
    if cash < 0:
        return balances, Outcome(order, opening, "insufficient_cash"), None
    if max(cash, holdings, fees) > MAX_AMOUNT:
        return balances, Outcome(order, opening, "range_error"), None
    fill = Fill(order, opening, price, scale, gross, config.fee)
    return Balances(cash, holdings, fees), Outcome(order, opening, "filled"), fill
