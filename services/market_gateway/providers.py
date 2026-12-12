"""Provider interface and deterministic synthetic provider."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from types import MappingProxyType
from typing import Mapping, Protocol
from zoneinfo import ZoneInfo

from packages.market_data import (
    Adjustment, Candle, ExchangeCapability, Interval, ProviderCapabilities, canonical_json,
)


@dataclass(frozen=True)
class ExchangeCalendar:
    timezone: str
    currency: str
    opens_at: time
    closes_at: time
    holidays: frozenset[date] = frozenset()
    weekdays: frozenset[int] = frozenset(range(5))

    def __post_init__(self) -> None:
        ZoneInfo(self.timezone)
        if self.opens_at.tzinfo or self.closes_at.tzinfo or self.opens_at >= self.closes_at:
            raise ValueError("expected a same-day session with naive local wall times")


# Example fixtures, not official exchange calendars (TODO DATA-006).
EXAMPLE_CALENDARS = MappingProxyType({
    "XNYS": ExchangeCalendar(
        "America/New_York", "USD", time(9, 30), time(16),
        frozenset({date(2026, 1, 1)}),
    ),
    "XNSE": ExchangeCalendar(
        "Asia/Kolkata", "INR", time(9, 15), time(15, 30),
        frozenset({date(2026, 1, 26)}),
    ),
})


@dataclass(frozen=True)
class CandleRequest:
    instrument_id: str
    exchange: str
    interval: Interval
    start: date
    end: date
    seed: int


class MarketDataProvider(Protocol):
    @property
    def capabilities(self) -> ProviderCapabilities: ...

    def candles(self, request: CandleRequest) -> tuple[Candle, ...]: ...


class SyntheticProvider:
    source = "synthetic"

    def __init__(self, calendars: Mapping[str, ExchangeCalendar] = EXAMPLE_CALENDARS):
        self._calendars = dict(calendars)
        self.capabilities = ProviderCapabilities(
            source=self.source,
            exchanges=tuple(
                ExchangeCapability(
                    exchange=exchange,
                    intervals=tuple(Interval),
                    feed_types=("synthetic",),
                    adjustments=(Adjustment.UNADJUSTED,),
                )
                for exchange in sorted(self._calendars)
            ),
        )

    def candles(self, request: CandleRequest) -> tuple[Candle, ...]:
        calendar = self._calendars[request.exchange]
        timezone = ZoneInfo(calendar.timezone)
        step = timedelta(minutes=request.interval.minutes)
        results = []
        for offset in range((request.end - request.start).days + 1):
            day = request.start + timedelta(days=offset)
            if day.weekday() not in calendar.weekdays or day in calendar.holidays:
                continue
            start = datetime.combine(day, calendar.opens_at, timezone).astimezone(UTC)
            end = datetime.combine(day, calendar.closes_at, timezone).astimezone(UTC)
            while start + step <= end:
                results.append(self._candle(request, calendar, start, step))
                start += step
        return tuple(results)

    def _candle(
        self, request: CandleRequest, calendar: ExchangeCalendar,
        start: datetime, step: timedelta,
    ) -> Candle:
        key = [request.seed, request.exchange, request.instrument_id, request.interval.value,
               start.isoformat()]
        digest = hashlib.sha256(canonical_json(key)).digest()
        opening = 10_000 + int.from_bytes(digest[:2], "big") % 2_000
        closing = opening + digest[2] - 128
        return Candle(
            instrument_id=request.instrument_id,
            exchange=request.exchange,
            currency=calendar.currency,
            exchange_timezone=calendar.timezone,
            interval=request.interval,
            price_scale=2,
            open=opening,
            high=max(opening, closing) + digest[3],
            low=min(opening, closing) - digest[4],
            close=closing,
            volume=int.from_bytes(digest[5:8], "big") % 20_000,
            market_timestamp=start,
            retrieved_at=start + step,
            source=self.source,
            adjustment=Adjustment.UNADJUSTED,
            origin="synthetic",
        )
