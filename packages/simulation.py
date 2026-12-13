"""Close-driven, single-instrument replay of gateway snapshots."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from packages.market_data import Candle, Snapshot


@dataclass(frozen=True)
class Fill:
    timestamp: datetime
    price: int


@dataclass(frozen=True)
class ReplayResult:
    status: Literal["completed", "no_market_data", "insufficient_data"]
    fills: tuple[Fill, ...] = ()
    expired_orders: int = 0


def _validate_candles(snapshot: Snapshot, duration: timedelta) -> None:
    request = snapshot.request
    previous_close = None
    for index, candle in enumerate(snapshot.candles):
        if (candle.instrument_id, candle.exchange, candle.interval) != (
            request.instrument_id, request.exchange, request.interval
        ):
            raise ValueError(f"Candle {index} does not match the requested instrument, exchange or interval")
        opening = candle.market_timestamp.astimezone(UTC)
        local_date = opening.astimezone(ZoneInfo(candle.exchange_timezone)).date()
        if not request.start <= local_date <= request.end:
            raise ValueError(f"Candle {index} opens outside the requested dates")
        if previous_close is not None and opening < previous_close:
            raise ValueError(f"Candle {index} opens before the previous candle closes")
        previous_close = opening + duration


def replay(
    snapshot: Snapshot,
    decide: Callable[[datetime, tuple[Candle, ...]], Literal["buy"] | None],
) -> ReplayResult:
    if snapshot.completeness != "complete":
        return ReplayResult("insufficient_data")
    if not snapshot.candles:
        return ReplayResult("no_market_data")
    if snapshot.availability == "unavailable":
        return ReplayResult("insufficient_data")

    duration = timedelta(minutes=snapshot.request.interval.minutes)
    _validate_candles(snapshot, duration)
    fills = []
    pending = False
    for count, candle in enumerate(snapshot.candles, start=1):
        opening = candle.market_timestamp.astimezone(UTC)
        if pending:
            fills.append(Fill(opening, candle.open))
        decision = decide(opening + duration, snapshot.candles[:count])
        if decision not in (None, "buy"):
            raise ValueError(f"Unsupported market decision: {decision!r}")
        pending = decision == "buy"
    return ReplayResult("completed", tuple(fills), int(pending))
