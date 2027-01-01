"""Close-driven, single-instrument replay of gateway snapshots."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from packages.accounting import (
    MAX_AMOUNT, AccountConfig, AccountView, Balances, Fill, Order, Outcome, minor_value, settle,
)
from packages.market_data import Candle, Snapshot


@dataclass(frozen=True)
class ReplayResult:
    status: Literal["completed", "no_market_data", "insufficient_data", "range_error"]
    state: AccountView
    fills: tuple[Fill, ...] = ()
    error_phase: Literal["settlement", "marking"] | None = None
    error_time: datetime | None = None

    @property
    def expired_orders(self) -> int:
        return sum(outcome.status == "expired" for outcome in self.state.outcomes)


def _validate_candles(snapshot: Snapshot, duration: timedelta, account: AccountConfig) -> None:
    request = snapshot.request
    previous_close = None
    for index, candle in enumerate(snapshot.candles):
        if (candle.instrument_id, candle.exchange, candle.interval) != (
            request.instrument_id, request.exchange, request.interval
        ):
            raise ValueError(f"Candle {index} does not match the requested instrument, exchange or interval")
        account.validate_candle(candle)
        opening = candle.market_timestamp.astimezone(UTC)
        local_date = opening.astimezone(ZoneInfo(candle.exchange_timezone)).date()
        if not request.start <= local_date <= request.end:
            raise ValueError(f"Candle {index} opens outside the requested dates")
        if previous_close is not None and opening < previous_close:
            raise ValueError(f"Candle {index} opens before the previous candle closes")
        previous_close = opening + duration


def _stop_phase(order: Order, candle: Candle) -> Literal["open", "close"] | None:
    """Exact scale comparison; OHLC touch timing is represented at the close."""
    if order.stop_price is None:
        return "open"
    threshold = order.stop_price * 10**candle.price_scale
    multiplier = 10**order.stop_price_scale
    if order.side == "buy":
        if candle.open * multiplier >= threshold:
            return "open"
        return "close" if candle.high * multiplier >= threshold else None
    if candle.open * multiplier <= threshold:
        return "open"
    return "close" if candle.low * multiplier <= threshold else None


def replay(
    snapshot: Snapshot,
    decide: Callable[[datetime, tuple[Candle, ...], AccountView], Order | None],
    *,
    account: AccountConfig,
) -> ReplayResult:
    balances = Balances(account.starting_cash)
    state = AccountView(balances, balances.cash, ())
    if snapshot.completeness != "complete":
        return ReplayResult("insufficient_data", state)
    if not snapshot.candles:
        return ReplayResult("no_market_data", state)
    if snapshot.availability == "unavailable":
        return ReplayResult("insufficient_data", state)

    duration = timedelta(minutes=snapshot.request.interval.minutes)
    _validate_candles(snapshot, duration, account)
    fills: list[Fill] = []
    outcomes: list[Outcome] = []
    seen_ids: set[str] = set()
    pending: list[Order] = []
    for count, candle in enumerate(snapshot.candles, start=1):
        opening = candle.market_timestamp.astimezone(UTC)
        closing = opening + duration
        waiting = []
        open_events = []
        close_events = []
        for order in pending:
            phase = _stop_phase(order, candle)
            if phase == "open":
                open_events.append((order, opening, None))
            elif phase == "close":
                close_events.append((order, closing, (order.stop_price, order.stop_price_scale)))
            else:
                waiting.append(order)
        # Opening events precede all intrabar touches. Ties use submission order.
        for order, event_time, quote in open_events + close_events:
            balances, outcome, fill = settle(order, event_time, candle, balances, account,
                                            reference_quote=quote)
            outcomes.append(outcome)
            if outcome.status == "range_error":
                state = AccountView(balances, None, tuple(outcomes))
                return ReplayResult("range_error", state, tuple(fills), "settlement", event_time)
            if fill is not None:
                fills.append(fill)
        pending = waiting

        equity = balances.cash + minor_value(
            balances.holdings, candle.close, candle.price_scale, account.currency_exponent
        )
        if equity > MAX_AMOUNT:
            state = AccountView(balances, None, tuple(outcomes))
            return ReplayResult("range_error", state, tuple(fills), "marking", closing)
        state = AccountView(balances, equity, tuple(outcomes))
        submitted = decide(closing, snapshot.candles[:count], state)
        if submitted is None:
            continue
        if not isinstance(submitted, Order):
            raise ValueError("Expected an Order or None")
        if submitted.order_id in seen_ids:
            outcomes.append(Outcome(submitted, closing, "duplicate_order_id"))
            continue
        seen_ids.add(submitted.order_id)
        if not submitted.valid_quantity:
            outcomes.append(Outcome(submitted, closing, "invalid_quantity"))
        elif account.max_order_quantity is not None and submitted.quantity > account.max_order_quantity:
            outcomes.append(Outcome(submitted, closing, "order_quantity_limit"))
        elif account.max_pending_orders is not None and len(pending) >= account.max_pending_orders:
            outcomes.append(Outcome(submitted, closing, "pending_order_limit"))
        else:
            pending.append(submitted)

    for order in pending:
        outcomes.append(Outcome(order, closing, "expired"))
    return ReplayResult("completed", AccountView(balances, equity, tuple(outcomes)), tuple(fills))
