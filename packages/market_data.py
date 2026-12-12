"""Versioned market-data contracts shared by the gateway and its clients."""

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


SCHEMA_VERSION = "1.0"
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


class Snapshot(ResponseStatus):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    source: str
    candles: tuple[Candle, ...]
    checksum: str = Field(pattern=r"^[a-f0-9]{64}$")


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def make_snapshot(
    candles: tuple[Candle, ...], source: str, status: ResponseStatus
) -> Snapshot:
    content = {
        **status.model_dump(mode="json"),
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "candles": [candle.model_dump(mode="json") for candle in candles],
    }
    checksum = hashlib.sha256(canonical_json(content)).hexdigest()
    return Snapshot(**content, checksum=checksum)
