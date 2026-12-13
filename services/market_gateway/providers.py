"""Provider interface and deterministic synthetic provider."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import cached_property
from importlib.resources import files
from types import MappingProxyType
from typing import Mapping, Protocol
from zoneinfo import ZoneInfo

from tzdata import IANA_VERSION

from packages.market_data import (
    Adjustment, Candle, CandleRequest, ExchangeCapability, Interval, ProviderCapabilities,
    snapshot_checksum, canonical_json,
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
        self.zone
        if self.opens_at.tzinfo or self.closes_at.tzinfo or self.opens_at >= self.closes_at:
            raise ValueError("expected a same-day session with naive local wall times")

    @cached_property
    def zone(self) -> ZoneInfo:
        # Use the same bundled rules whose version is included in the revision.
        ZoneInfo(self.timezone)
        with files("tzdata.zoneinfo").joinpath(*self.timezone.split("/")).open("rb") as data:
            return ZoneInfo.from_file(data, key=self.timezone)

    @cached_property
    def revision(self) -> str:
        return snapshot_checksum({
            "timezone": self.timezone,
            "tzdb": IANA_VERSION,
            "currency": self.currency,
            "opens_at": self.opens_at.isoformat(),
            "closes_at": self.closes_at.isoformat(),
            "holidays": sorted(day.isoformat() for day in self.holidays),
            "weekdays": sorted(self.weekdays),
        })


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
class CandleSchedule:
    revision: str
    timestamps: tuple[datetime, ...]


class MarketDataProvider(Protocol):
    @property
    def provider_id(self) -> str: ...

    @property
    def capabilities(self) -> ProviderCapabilities: ...

    def candles(self, request: CandleRequest) -> tuple[Candle, ...]: ...

    def schedule(self, request: CandleRequest) -> CandleSchedule: ...


class SyntheticProvider:
    provider_id = "equiterm.synthetic"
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

    def schedule(self, request: CandleRequest) -> CandleSchedule:
        calendar = self._calendars[request.exchange]
        step = timedelta(minutes=request.interval.minutes)
        timestamps = []
        for offset in range((request.end - request.start).days + 1):
            day = request.start + timedelta(days=offset)
            if day.weekday() not in calendar.weekdays or day in calendar.holidays:
                continue
            start = datetime.combine(day, calendar.opens_at, calendar.zone).astimezone(UTC)
            end = datetime.combine(day, calendar.closes_at, calendar.zone).astimezone(UTC)
            while start + step <= end:
                timestamps.append(start)
                start += step
        return CandleSchedule(calendar.revision, tuple(timestamps))

    def candles(self, request: CandleRequest) -> tuple[Candle, ...]:
        calendar = self._calendars[request.exchange]
        step = timedelta(minutes=request.interval.minutes)
        return tuple(
            self._candle(request, calendar, timestamp, step)
            for timestamp in self.schedule(request).timestamps
        )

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
