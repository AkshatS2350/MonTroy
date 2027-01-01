"""Versioned market-data contracts shared by the gateway and its clients."""

import hashlib
import json
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


SCHEMA_VERSION = "1.0"
SNAPSHOT_SCHEMA_VERSION = "1.1"
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]


class Interval(StrEnum):
    ONE_MINUTE = "1m"
    FIVE_MINUTES = "5m"
    FIFTEEN_MINUTES = "15m"

    @property
    def minutes(self) -> int:
        return int(self.value[:-1])


class Adjustment(StrEnum):
    UNADJUSTED = "unadjusted"
    SPLIT_ADJUSTED = "split_adjusted"
    TOTAL_RETURN = "total_return"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResponseStatus(Contract):
    freshness: Literal["fresh", "delayed", "stale", "not_applicable"]
    completeness: Literal["complete", "partial", "unknown"]
    origin: Literal["real", "synthetic"]
    availability: Literal["available", "unavailable"]


class ResponseProvenance(Contract):
    source: str = Field(min_length=1)
    market_timestamp: AwareDatetime | None
    retrieved_at: AwareDatetime


class Candle(Contract):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    instrument_id: str = Field(min_length=1)
    exchange: str = Field(min_length=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    exchange_timezone: str = Field(min_length=1)
    interval: Interval
    price_scale: Annotated[int, Field(strict=True, ge=0, le=9)]
    open: NonNegativeInt
    high: NonNegativeInt
    low: NonNegativeInt
    close: NonNegativeInt
    volume: NonNegativeInt
    market_timestamp: AwareDatetime
    retrieved_at: AwareDatetime
    source: str = Field(min_length=1)
    adjustment: Adjustment
    origin: Literal["real", "synthetic"]

    @field_validator("exchange_timezone")
    @classmethod
    def validate_exchange_timezone(cls, value: str) -> str:
        try:
            if value in {"localtime", "posixrules"} or value.startswith(("posix/", "right/")):
                raise ValueError
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("expected a valid IANA timezone identifier") from exc
        return value

    @model_validator(mode="after")
    def validate_candle(self) -> "Candle":
        if not (self.low <= min(self.open, self.close)
                <= max(self.open, self.close) <= self.high):
            raise ValueError("open and close must lie between low and high")
        if self.retrieved_at < self.market_timestamp:
            raise ValueError("retrieved_at precedes the market timestamp")
        return self


class ExchangeCapability(Contract):
    exchange: str
    intervals: tuple[Interval, ...]
    feed_types: tuple[str, ...]
    adjustments: tuple[Adjustment, ...]


class ProviderCapabilities(Contract):
    source: str
    exchanges: tuple[ExchangeCapability, ...]


class CandleRequest(Contract):
    instrument_id: str = Field(min_length=1, max_length=64)
    exchange: str = Field(min_length=1)
    interval: Interval
    start: date
    end: date
    seed: int = Field(default=0, ge=0, le=2**32 - 1)

    @field_validator("instrument_id")
    @classmethod
    def validate_instrument_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("instrument_id must be nonblank")
        return value


class SnapshotContent(ResponseStatus, ResponseProvenance):
    schema_version: Literal["1.1"] = SNAPSHOT_SCHEMA_VERSION
    request: CandleRequest
    provider_id: str = Field(min_length=1)
    calendar_revision: str = Field(min_length=1)
    retrieved_at: AwareDatetime | None
    candles: tuple[Candle, ...]


class Snapshot(SnapshotContent):
    checksum: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def verify_checksum(self) -> "Snapshot":
        content = self.model_dump(mode="json", exclude={"checksum"})
        if self.checksum != snapshot_checksum(content):
            raise ValueError("snapshot checksum does not match its content")
        return self


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def snapshot_checksum(content: dict) -> str:
    return hashlib.sha256(canonical_json(content)).hexdigest()


def make_snapshot(
    candles: tuple[Candle, ...],
    source: str,
    status: ResponseStatus,
    *,
    request: CandleRequest,
    provider_id: str,
    calendar_revision: str,
) -> Snapshot:
    content = SnapshotContent(
        **status.model_dump(),
        source=source,
        request=request,
        provider_id=provider_id,
        calendar_revision=calendar_revision,
        candles=candles,
        market_timestamp=max((candle.market_timestamp for candle in candles), default=None),
        retrieved_at=max((candle.retrieved_at for candle in candles), default=None),
    )
    payload = content.model_dump(mode="json")
    return Snapshot(**payload, checksum=snapshot_checksum(payload))
